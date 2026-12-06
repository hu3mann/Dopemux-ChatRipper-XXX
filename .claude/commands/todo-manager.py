#!/usr/bin/env python3
"""
Advanced Todo Manager
Comprehensive todo system with MCP integration and markdown management
"""

import json
import re
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass
from functools import wraps

@dataclass
class TodoTask:
    id: str
    title: str
    description: str = ""
    priority: str = "medium"
    status: str = "TODO"
    dependencies: List[str] = None
    created: str = ""
    updated: str = ""
    context: str = ""
    related_files: List[str] = None
    implementation_notes: str = ""
    acceptance_criteria: List[str] = None

    def __post_init__(self):
        if self.dependencies is None:
            self.dependencies = []
        if self.related_files is None:
            self.related_files = []
        if self.acceptance_criteria is None:
            self.acceptance_criteria = []
        if not self.created:
            self.created = datetime.now().isoformat()
        if not self.updated:
            self.updated = datetime.now().isoformat()

def serialized_write(method):
    """Serialize cooperating task-manager writers for the whole operation."""
    @wraps(method)
    def locked(self, *args, **kwargs):
        try:
            import fcntl
        except ImportError as e:
            raise RuntimeError('Task writes require Unix advisory file locking') from e
        with open(self.todos_dir / '.todo-manager.lock', 'a') as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            return method(self, *args, **kwargs)
    return locked

class TodoManager:
    def __init__(self):
        self.todos_dir = Path('.claude/todos')
        self.todos_dir.mkdir(exist_ok=True)

        # Create priority directories
        for priority in ['high', 'medium', 'low']:
            (self.todos_dir / priority).mkdir(exist_ok=True)

        # Create main tracking files
        self.active_file = self.todos_dir / 'active.md'
        self.completed_file = self.todos_dir / 'completed.md'
        self.backlog_file = self.todos_dir / 'backlog.md'

        # Create MCP integration data
        self.mcp_data_file = self.todos_dir / 'mcp_integration.json'

    def _get_timestamp_id(self) -> str:
        """Generate timestamp-based ID"""
        return datetime.now().strftime("%Y%m%d-%H%M%S")

    def _parse_task_markdown(self, content: str) -> Optional[TodoTask]:
        """Parse markdown task content into TodoTask object"""
        try:
            lines = content.split('\n')
            task = TodoTask("", "")

            # Extract basic info
            for line in lines:
                if line.startswith('## Task: '):
                    task.title = line.replace('## Task: ', '').strip()
                elif line.startswith('- **ID**: '):
                    task.id = line.replace('- **ID**: ', '').strip()
                elif line.startswith('- **Priority**: '):
                    task.priority = line.replace('- **Priority**: ', '').strip().lower()
                elif line.startswith('- **Status**: '):
                    task.status = line.replace('- **Status**: ', '').strip().upper()
                elif line.startswith('- **Dependencies**: '):
                    deps_str = line.replace('- **Dependencies**: ', '').strip()
                    if deps_str != 'None':
                        task.dependencies = [d.strip('[] ') for d in deps_str.split(',')]
                elif line.startswith('- **Context**: '):
                    task.context = line.replace('- **Context**: ', '').strip()

            # Extract description
            desc_match = re.search(r'### Description\s*\n(.*?)(?=###|$)', content, re.DOTALL)
            if desc_match:
                task.description = desc_match.group(1).strip()

            # Extract implementation notes
            notes_match = re.search(r'### Implementation Notes\s*\n(.*?)(?=###|$)', content, re.DOTALL)
            if notes_match:
                task.implementation_notes = notes_match.group(1).strip()

            return task if task.title and task.id else None

        except Exception as e:
            print(f"Error parsing task markdown: {e}")
            return None

    @serialized_write
    def add_task(self, title: str, priority: str = "medium", description: str = "",
                 dependencies: List[str] = None, context: str = "") -> TodoTask:
        """Add new task"""
        priority = priority.lower()
        if priority not in {'high', 'medium', 'low'}:
            raise ValueError("Priority must be high, medium, or low")
        task_id = self._get_timestamp_id()
        filename = self._task_filename(task_id)
        if any((self.todos_dir / directory / filename).exists()
               for directory in ('high', 'medium', 'low', 'completed', 'backlog')):
            raise FileExistsError(f"Task ID already exists: {task_id}")
        task = TodoTask(
            id=task_id,
            title=title,
            priority=priority.lower(),
            description=description,
            dependencies=dependencies or [],
            context=context or "manual_entry"
        )

        # Save to individual file
        self._save_task_to_file(task)

        # Update active.md
        self._update_active_file()

        print(f"✅ Added task: {task.title} (ID: {task.id})")
        return task

    def _save_task_to_file(self, task: TodoTask):
        """Save individual task to file"""
        priority_dir = self.todos_dir / task.priority
        priority_dir.mkdir(exist_ok=True)

        filename = f"task_{task.id.replace('-', '_').replace(':', '_')}.md"
        filepath = priority_dir / filename

        content = f"""## Task: {task.title}
- **ID**: {task.id}
- **Priority**: {task.priority.title()}
- **Status**: {task.status}
- **Context**: {task.context}
- **Dependencies**: {', '.join(f'[{d}]' for d in task.dependencies) if task.dependencies else 'None'}

### Description
{task.description or 'Task description to be added'}

### Acceptance Criteria
- [ ] {task.title} implemented
- [ ] Tests passing
- [ ] Documentation updated

### Implementation Notes
{task.implementation_notes or 'Implementation details to be added'}

### Related Files
{chr(10).join(f'- {f}' for f in task.related_files) if task.related_files else '- TBD'}

### ConPort Integration
- **Memory Key**: task_{task.id}
- **Tags**: {task.priority}, {task.context}, todo
"""

        self._write_task_markdown(filepath, content, replace=False)

    @staticmethod
    def _write_task_markdown(path: Path, content: str, *, replace: bool):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
                temporary = Path(f.name)
                f.write(content)
            if replace:
                os.replace(temporary, path)
            else:
                os.link(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _task_filename(task_id: str) -> str:
        if not re.fullmatch(r'[A-Za-z0-9_:-]+', task_id):
            raise ValueError('Invalid task ID')
        return f"task_{task_id.replace('-', '_').replace(':', '_')}.md"

    def _update_active_file(self):
        """Update the main active.md file with current tasks"""
        content = ["# Active Tasks\n"]

        for priority in ['high', 'medium', 'low']:
            priority_dir = self.todos_dir / priority
            if not priority_dir.exists():
                continue

            content.append(f"\n## {priority.title()} Priority\n")

            for task_file in sorted(priority_dir.glob("*.md")):
                try:
                    with open(task_file, 'r') as f:
                        task_content = f.read()

                    # Extract basic info for summary
                    title_match = re.search(r'## Task: (.+)', task_content)
                    id_match = re.search(r'- \*\*ID\*\*: (.+)', task_content)
                    status_match = re.search(r'- \*\*Status\*\*: (.+)', task_content)

                    if title_match and id_match:
                        status = status_match.group(1) if status_match else 'TODO'
                        content.append(f"- [{id_match.group(1)}] {title_match.group(1)} - {status}")

                except Exception:
                    content.append(f"- Error reading {task_file.name}")

        content.append(
            "\n---\n"
            "*This file is maintained automatically. Use `/todo-add`, `/todo-complete`, "
            "`/todo-priority` commands to manage tasks.*"
        )

        self._write_task_markdown(self.active_file, '\n'.join(content), replace=True)

    @serialized_write
    def complete_task(self, task_id: str) -> bool:
        """Complete an active task, or repair the summary for an archived one."""
        task = self.find_task_by_id(task_id)
        if not task:
            print(f"❌ Task {task_id} not found")
            return False
        filename = self._task_filename(task.id)
        archived = self.todos_dir / 'completed' / filename
        try:
            if archived.exists():
                if task.status != 'COMPLETED':
                    raise ValueError('Archived task does not have completed status')
            elif not self._move_task_file(task, 'completed'):
                return False
            self._update_completed_file(task)
            self._update_active_file()
        except (OSError, ValueError) as e:
            print(f"❌ Could not complete task: {e}")
            return False
        print(f"✅ Completed task: {task.title} (ID: {task.id})")
        return True

    def _move_task_file(self, task: TodoTask, destination: str) -> bool:
        """Copy to a new path without overwriting, then remove the source."""
        priorities = {'high', 'medium', 'low'}
        if task.priority not in priorities or destination not in priorities | {'completed'}:
            print('❌ Invalid task priority or destination')
            return False
        filename = self._task_filename(task.id)
        source = self.todos_dir / task.priority / filename
        target_dir = self.todos_dir / destination
        target = target_dir / filename
        if not source.is_file():
            print(f"❌ Task source missing: {source}")
            return False
        content = source.read_text()
        if destination == 'completed':
            content, count = re.subn(r'(?m)^- \*\*Status\*\*: .*$', '- **Status**: COMPLETED', content, count=1)
            if count != 1:
                raise ValueError('Task status is missing')
            content += f"\n### Completion Notes\n- **Completed**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n- **Status**: COMPLETED\n"
        else:
            content, count = re.subn(r'(?m)^- \*\*Priority\*\*: .*$', f'- **Priority**: {destination.title()}', content, count=1)
            if count != 1:
                raise ValueError('Task priority is missing')
        target_dir.mkdir(exist_ok=True)
        self._write_task_markdown(target, content, replace=False)
        try:
            source.unlink()
        except OSError:
            target.unlink()
            raise
        return True

    def _update_completed_file(self, task: TodoTask):
        """Record each completed ID once, retaining existing summary content."""
        if self.completed_file.exists():
            content = self.completed_file.read_text()
        else:
            content = "# Completed Tasks\n\n## Today\n<!-- Tasks completed today will appear here -->\n\n## This Week\n<!-- Tasks completed this week will appear here -->\n\n## This Month\n<!-- Tasks completed this month will appear here -->\n"
        if re.search(r'(?m)^- \[' + re.escape(task.id) + r'\] ', content):
            return
        marker = "## Today\n"
        if marker not in content:
            raise ValueError('Completed summary is missing the Today section')
        entry = f"### {datetime.now().strftime('%Y-%m-%d')}\n- [{task.id}] {task.title} - {task.priority.title()} priority\n"
        content = content.replace(marker, marker + entry, 1)
        self._write_task_markdown(self.completed_file, content, replace=True)

    def find_task_by_id(self, task_id: str) -> Optional[TodoTask]:
        """Find task by ID across all directories"""
        for priority_dir in [self.todos_dir / p for p in ['high', 'medium', 'low', 'completed', 'backlog']]:
            if not priority_dir.exists():
                continue

            for task_file in priority_dir.glob("*.md"):
                try:
                    with open(task_file, 'r') as f:
                        content = f.read()

                    if f'- **ID**: {task_id}' in content.splitlines():
                        return self._parse_task_markdown(content)
                except Exception:
                    continue

        return None

    def get_status_summary(self) -> Dict[str, Any]:
        """Get comprehensive status summary"""
        summary = {
            'total_active': 0,
            'by_priority': {'high': 0, 'medium': 0, 'low': 0},
            'by_status': {},
            'recent_completed': []
        }

        # Count active tasks
        for priority in ['high', 'medium', 'low']:
            priority_dir = self.todos_dir / priority
            if priority_dir.exists():
                count = len(list(priority_dir.glob("*.md")))
                summary['by_priority'][priority] = count
                summary['total_active'] += count

        # Count completed tasks (last 7 days)
        if self.completed_file.exists():
            try:
                with open(self.completed_file, 'r') as f:
                    content = f.read()

                # Simple count of recent completions
                today = datetime.now().date()
                summary['completed_this_week'] = content.count(str(today.year))
                summary['completed_today'] = content.count(str(today))

            except Exception:
                summary['completed_this_week'] = 0
                summary['completed_today'] = 0

        return summary

    @serialized_write
    def update_task_priority(self, task_id: str, new_priority: str) -> bool:
        """Move an active task without changing its status or notes."""
        new_priority = new_priority.lower()
        if new_priority not in {'high', 'medium', 'low'}:
            print('❌ Priority must be high, medium, or low')
            return False
        task = self.find_task_by_id(task_id)
        if not task:
            print(f"❌ Task {task_id} not found")
            return False
        old_priority = task.priority
        try:
            source = self.todos_dir / old_priority / self._task_filename(task.id)
            if old_priority not in {'high', 'medium', 'low'} or not source.is_file():
                print('❌ Active task source missing or invalid')
                return False
            if old_priority == new_priority:
                print(f"Task {task_id} already has priority: {new_priority}")
                return True
            if not self._move_task_file(task, new_priority):
                return False
            self._update_active_file()
        except (OSError, ValueError) as e:
            print(f"❌ Could not update priority: {e}")
            return False
        print(f"✅ Updated priority: {task.title} ({old_priority} → {new_priority})")
        return True

def main():
    manager = TodoManager()

    if len(sys.argv) < 2:
        print("Usage: python todo-manager.py <command> [args...]")
        print("\nCommands:")
        print("  add <title> [priority] [description] - Add new task")
        print("  complete <task_id> - Mark task as completed")
        print("  priority <task_id> <high|medium|low> - Change task priority")
        print("  status - Show status summary")
        print("  find <task_id> - Find and display task")
        return

    command = sys.argv[1].lower()

    try:
        if command == "add":
            if len(sys.argv) < 3:
                print("Usage: add <title> [priority] [description]")
                return

            title = sys.argv[2]
            priority = sys.argv[3] if len(sys.argv) > 3 else "medium"
            description = sys.argv[4] if len(sys.argv) > 4 else ""

            manager.add_task(title, priority, description)

        elif command == "complete":
            if len(sys.argv) < 3:
                print("Usage: complete <task_id>")
                return

            if not manager.complete_task(sys.argv[2]):
                sys.exit(1)

        elif command == "priority":
            if len(sys.argv) < 4:
                print("Usage: priority <task_id> <high|medium|low>")
                return

            if not manager.update_task_priority(sys.argv[2], sys.argv[3]):
                sys.exit(1)

        elif command == "status":
            summary = manager.get_status_summary()
            print("=== Todo Status Summary ===")
            print(f"Active Tasks: {summary['total_active']}")
            print(f"  High Priority: {summary['by_priority']['high']}")
            print(f"  Medium Priority: {summary['by_priority']['medium']}")
            print(f"  Low Priority: {summary['by_priority']['low']}")
            print(f"Completed This Week: {summary.get('completed_this_week', 0)}")
            print(f"Completed Today: {summary.get('completed_today', 0)}")

        elif command == "find":
            if len(sys.argv) < 3:
                print("Usage: find <task_id>")
                return

            task = manager.find_task_by_id(sys.argv[2])
            if task:
                print(f"Task: {task.title}")
                print(f"ID: {task.id}")
                print(f"Priority: {task.priority}")
                print(f"Status: {task.status}")
                print(f"Description: {task.description}")
            else:
                print(f"Task {sys.argv[2]} not found")

        else:
            print(f"Unknown command: {command}")

    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()
