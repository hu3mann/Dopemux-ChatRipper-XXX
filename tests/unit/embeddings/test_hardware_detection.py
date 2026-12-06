"""Tests for hardware detection functionality."""

import pytest
from types import SimpleNamespace
from unittest.mock import Mock

import chatx.embeddings.hardware as hardware
from chatx.embeddings.hardware import (
    HardwareDetector,
    HardwareInfo,
    get_optimal_device,
    get_recommended_batch_size
)


@pytest.fixture
def optional_hardware_modules(monkeypatch):
    """Inject shape-compatible optional modules without installing them."""
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(
            is_available=Mock(return_value=False),
            device_count=Mock(return_value=0),
        ),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=Mock(return_value=False))),
    )
    fake_psutil = SimpleNamespace(
        virtual_memory=Mock(return_value=SimpleNamespace(total=8 * 1024**3)),
        cpu_count=Mock(return_value=4),
    )
    monkeypatch.setattr(hardware, "torch", fake_torch, raising=False)
    monkeypatch.setattr(hardware, "psutil", fake_psutil, raising=False)
    monkeypatch.setattr(hardware, "TORCH_AVAILABLE", True)
    monkeypatch.setattr(hardware, "PSUTIL_AVAILABLE", True)
    return fake_torch, fake_psutil


class TestHardwareDetector:
    """Test HardwareDetector functionality."""
    
    def test_detect_apple_silicon(self, optional_hardware_modules):
        """Test detection on Apple Silicon Mac."""
        fake_torch, fake_psutil = optional_hardware_modules
        fake_torch.cuda.is_available.return_value = False
        fake_torch.backends.mps.is_available.return_value = True
        fake_psutil.virtual_memory.return_value = SimpleNamespace(total=16 * 1024**3)
        fake_psutil.cpu_count.return_value = 8
        
        detector = HardwareDetector()
        info = detector.detect()
        
        assert info.has_cuda is False
        assert info.has_mps is True
        assert info.memory_gb == 16.0
        assert info.cpu_cores == 8
        assert info.recommended_device == "mps"
    
    def test_detect_cuda_system(self, optional_hardware_modules):
        """Test detection on CUDA-enabled system."""
        fake_torch, fake_psutil = optional_hardware_modules
        fake_torch.cuda.is_available.return_value = True
        fake_torch.cuda.device_count.return_value = 1
        fake_torch.backends.mps.is_available.return_value = False
        fake_psutil.virtual_memory.return_value = SimpleNamespace(total=32 * 1024**3)
        fake_psutil.cpu_count.return_value = 16
        
        detector = HardwareDetector()
        info = detector.detect()
        
        assert info.has_cuda is True
        assert info.has_mps is False
        assert info.memory_gb == 32.0
        assert info.cpu_cores == 16
        assert info.recommended_device == "cuda"
    
    def test_detect_cpu_only(self, optional_hardware_modules):
        """Test detection on CPU-only system."""
        fake_torch, fake_psutil = optional_hardware_modules
        fake_torch.cuda.is_available.return_value = False
        fake_torch.backends.mps.is_available.return_value = False
        fake_psutil.virtual_memory.return_value = SimpleNamespace(total=8 * 1024**3)
        fake_psutil.cpu_count.return_value = 4
        
        detector = HardwareDetector()
        info = detector.detect()
        
        assert info.has_cuda is False
        assert info.has_mps is False
        assert info.memory_gb == 8.0
        assert info.cpu_cores == 4
        assert info.recommended_device == "cpu"
    
    def test_detect_handles_exceptions(self, optional_hardware_modules):
        """Test graceful handling of detection exceptions."""
        fake_torch, _ = optional_hardware_modules
        fake_torch.cuda.is_available.side_effect = RuntimeError("CUDA error")
        fake_torch.backends.mps.is_available.side_effect = RuntimeError("MPS error")
        
        detector = HardwareDetector()
        info = detector.detect()
        
        # Should fall back to CPU with minimal specs
        assert info.has_cuda is False
        assert info.has_mps is False
        assert info.recommended_device == "cpu"
        assert info.memory_gb > 0
        assert info.cpu_cores > 0

    def test_missing_optional_modules_uses_conservative_defaults(self, monkeypatch):
        """Test missing optional imports keep the CPU fallback usable."""
        monkeypatch.setattr(hardware, "TORCH_AVAILABLE", False)
        monkeypatch.setattr(hardware, "PSUTIL_AVAILABLE", False)

        info = HardwareDetector().detect()

        assert info.has_cuda is False
        assert info.has_mps is False
        assert info.memory_gb == 8.0
        assert info.cpu_cores == 4
        assert info.recommended_device == "cpu"


class TestOptimalDevice:
    """Test optimal device selection logic."""
    
    def test_get_optimal_device_cuda_preferred(self):
        """Test CUDA is preferred when available."""
        hardware = HardwareInfo(
            has_cuda=True,
            has_mps=True,
            memory_gb=16.0,
            cpu_cores=8,
            recommended_device="cuda"
        )
        
        device = get_optimal_device(hardware, model_size_mb=2800)
        assert device == "cuda"
    
    def test_get_optimal_device_mps_fallback(self):
        """Test MPS fallback when CUDA unavailable."""
        hardware = HardwareInfo(
            has_cuda=False,
            has_mps=True,
            memory_gb=16.0,
            cpu_cores=8,
            recommended_device="mps"
        )
        
        device = get_optimal_device(hardware, model_size_mb=2800)
        assert device == "mps"
    
    def test_get_optimal_device_cpu_fallback(self):
        """Test CPU fallback for large models on low memory."""
        hardware = HardwareInfo(
            has_cuda=False,
            has_mps=True,
            memory_gb=4.0,  # Low memory
            cpu_cores=4,
            recommended_device="cpu"
        )
        
        device = get_optimal_device(hardware, model_size_mb=6000)  # Large model
        assert device == "cpu"
    
    def test_get_optimal_device_respects_preference(self):
        """Test explicit device preference is honored."""
        hardware = HardwareInfo(
            has_cuda=True,
            has_mps=True,
            memory_gb=16.0,
            cpu_cores=8,
            recommended_device="cuda"
        )
        
        device = get_optimal_device(hardware, model_size_mb=1000, preferred_device="mps")
        assert device == "mps"


class TestBatchSizeRecommendation:
    """Test batch size recommendation logic."""
    
    def test_recommend_batch_size_cuda(self):
        """Test batch size for CUDA devices."""
        hardware = HardwareInfo(
            has_cuda=True,
            has_mps=False,
            memory_gb=24.0,
            cpu_cores=16,
            recommended_device="cuda"
        )
        
        batch_size = get_recommended_batch_size(hardware, "cuda", model_size_mb=2800)
        assert batch_size >= 16  # Large model reduces batch size
        assert batch_size <= 512
    
    def test_recommend_batch_size_mps(self):
        """Test batch size for MPS devices."""
        hardware = HardwareInfo(
            has_cuda=False,
            has_mps=True,
            memory_gb=16.0,
            cpu_cores=8,
            recommended_device="mps"
        )
        
        batch_size = get_recommended_batch_size(hardware, "mps", model_size_mb=2800)
        assert batch_size >= 16
        assert batch_size <= 128
    
    def test_recommend_batch_size_cpu(self):
        """Test batch size for CPU-only systems."""
        hardware = HardwareInfo(
            has_cuda=False,
            has_mps=False,
            memory_gb=8.0,
            cpu_cores=4,
            recommended_device="cpu"
        )
        
        batch_size = get_recommended_batch_size(hardware, "cpu", model_size_mb=2800)
        assert batch_size >= 1  # Large model reduces batch size further
        assert batch_size <= 32
    
    def test_recommend_batch_size_scales_with_memory(self):
        """Test batch size scales appropriately with available memory."""
        low_memory = HardwareInfo(
            has_cuda=True, has_mps=False, memory_gb=8.0, 
            cpu_cores=8, recommended_device="cuda"
        )
        high_memory = HardwareInfo(
            has_cuda=True, has_mps=False, memory_gb=32.0,
            cpu_cores=16, recommended_device="cuda"
        )
        
        low_batch = get_recommended_batch_size(low_memory, "cuda", model_size_mb=2800)
        high_batch = get_recommended_batch_size(high_memory, "cuda", model_size_mb=2800)
        
        assert high_batch > low_batch
