"""Task tracker parsing functionality for TASK_TRACKER.md files.

This module provides utilities to parse markdown task tracker files with GitHub-style
checkboxes and extract incomplete implementation tasks for automated workflow management.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

logger = logging.getLogger(__name__)

# Compiled regex patterns for better performance
# Handles both "- [ ]" and "[ ]" formats
CHECKBOX_PATTERN = re.compile(r"^(-\s*)?\[([\s]|[xX])\]")
BOLD_PATTERN = re.compile(r"\*\*([^*]+)\*\*")
ITALIC_PATTERN = re.compile(r"\*([^*]+)\*")
LINK_REFERENCE_PATTERN = re.compile(r"\s*-\s*\[[^\]]+\]\([^\)]+\)\s*$")
MARKDOWN_LINK_PATTERN = re.compile(r"\[([^\]]+)\]\([^\)]+\)")
CHECKBOX_REMOVE_PATTERN = re.compile(r"^\s*(-\s*)?\[[\s\w]\]\s*")
WHITESPACE_PATTERN = re.compile(r"\s+")
# Group 1 is the step number, group 2 the raw title; callers rely on .match
# accepting exactly the headers with a non-blank title
STEP_HEADER_PATTERN = re.compile(r"^### Step (\d+): (\S.*)")

# Template for creating new TASK_TRACKER.md files
TASK_TRACKER_TEMPLATE = """# Task Status Tracker

## Instructions for LLM

This tracks **Feature Implementation** consisting of multiple **Tasks**.

**How to update tasks:**
1. Change [ ] to [x] when implementation step is fully complete (code + checks pass)
2. Change [x] to [ ] if task needs to be reopened
3. Add brief notes in the linked detail files if needed
4. Keep it simple - just GitHub-style checkboxes

**Task format:**
- [x] = Task complete (code + all checks pass)
- [ ] = Task not complete
- Each task links to a detail file in steps/ folder

---

## Tasks

- [ ] Step 1: TODO
- [ ] Step 2: TODO

## Pull Request
"""


class TaskTrackerStatus(StrEnum):
    """Status of the task tracker: COMPLETE, INCOMPLETE, N_A, ERROR."""

    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"
    N_A = "N_A"
    ERROR = "ERROR"


@dataclass
class TaskInfo:
    """Simple data model for task information.

    Attributes:
        name: Clean task name without markdown formatting
        is_complete: True if task is marked as complete ([x] or [X])
        line_number: Line number, 1-based, counted from the line after the
            section header
        indentation_level: Indentation depth (0 for top-level, 1 for first indent, etc.)
    """

    name: str
    is_complete: bool
    line_number: int
    indentation_level: int


class TaskTrackerError(Exception):
    """Base exception for task tracker issues."""


class TaskTrackerFileNotFoundError(TaskTrackerError):
    """TASK_TRACKER.md file not found."""


class TaskTrackerSectionNotFoundError(TaskTrackerError):
    """Implementation Steps section not found."""


def _read_task_tracker(folder_path: str) -> str:
    """Read TASK_TRACKER.md file content, raise exception if missing.

    Args:
        folder_path: Path to folder containing TASK_TRACKER.md

    Returns:
        Content of TASK_TRACKER.md file

    Raises:
        TaskTrackerFileNotFoundError: If TASK_TRACKER.md file doesn't exist
    """
    tracker_path = Path(folder_path) / "TASK_TRACKER.md"

    if not tracker_path.exists():
        raise TaskTrackerFileNotFoundError(
            f"TASK_TRACKER.md not found at {tracker_path}"
        )

    return tracker_path.read_text(encoding="utf-8")


def _find_implementation_section(content: str) -> str:
    """Find and extract Implementation Steps or Tasks section, raise exception if missing.

    Uses boundary-based extraction: finds content between the Tasks/Implementation Steps
    header and the Pull Request header (or end of file if no Pull Request section).

    Args:
        content: Full TASK_TRACKER.md content

    Returns:
        Content of Implementation Steps or Tasks section (without header)

    Raises:
        TaskTrackerSectionNotFoundError: If Implementation Steps or Tasks section not found
    """
    lines = content.split("\n")
    start_line: int | None = None
    start_header: str | None = None
    end_line: int | None = None
    end_header: str = "end of file"

    for i, line in enumerate(lines):
        # Check for section headers (## or ###)
        if line.strip().startswith("##"):
            header_text = line.strip().lstrip("#").strip().lower()

            # Look for start marker: "implementation steps" or "tasks"
            if start_line is None:
                if "implementation steps" in header_text or header_text == "tasks":
                    start_line = i + 1  # Start after the header line
                    start_header = line.strip()
            else:
                # Look for end marker: a header whose whole text is "pull request"
                if header_text == "pull request":
                    end_line = i
                    end_header = line.strip()
                    break

    # Check if we found the start marker
    if start_line is None or start_header is None:
        raise TaskTrackerSectionNotFoundError(
            "Implementation Steps or Tasks section not found in TASK_TRACKER.md"
        )

    # If no end marker found, use end of file
    if end_line is None:
        end_line = len(lines)

    # Extract lines between boundaries
    impl_lines = lines[start_line:end_line]
    line_count = len(impl_lines)

    logger.debug(
        "Found Tasks section between '%s' and '%s', lines %d to %d (%d lines)",
        start_header,
        end_header,
        start_line + 1,  # 1-based for human readability
        end_line,
        line_count,
    )

    return "\n".join(impl_lines)


def is_task_line(line: str) -> tuple[bool, bool]:
    """Detect if line is a task and whether it's complete.

    Args:
        line: Line of text to check

    Returns:
        Tuple of (is_task_line, is_complete)
    """
    stripped = line.strip()

    # Match task lines: "- [ ]" or "- [x]" or "[ ]" or "[x]" or "[X]"
    match = CHECKBOX_PATTERN.match(stripped)
    if not match:
        return False, False

    checkbox_content = match.group(2).strip().lower()
    is_complete = checkbox_content == "x"

    return True, is_complete


def clean_task_name(raw_line: str) -> str:
    """Clean task name by removing markdown formatting and extra whitespace.

    Args:
        raw_line: Raw line containing task checkbox and name

    Returns:
        Cleaned task name
    """
    # Remove checkbox pattern at start
    cleaned = CHECKBOX_REMOVE_PATTERN.sub("", raw_line)

    # Remove markdown bold/italic formatting
    cleaned = BOLD_PATTERN.sub(r"\1", cleaned)  # **bold**
    cleaned = ITALIC_PATTERN.sub(r"\1", cleaned)  # *italic*

    # Remove link references like "- [file.md](path)" at the end
    cleaned = LINK_REFERENCE_PATTERN.sub("", cleaned)

    # Remove markdown links: [text](url)
    cleaned = MARKDOWN_LINK_PATTERN.sub(r"\1", cleaned)

    # Clean up multiple spaces and strip
    cleaned = WHITESPACE_PATTERN.sub(" ", cleaned).strip()

    return cleaned


def _parse_task_lines(section_content: str) -> list[TaskInfo]:
    """Parse individual task lines and extract TaskInfo objects with indentation levels.

    Args:
        section_content: Content of Implementation Steps section

    Returns:
        List of TaskInfo objects with line numbers and indentation levels
    """
    if not section_content.strip():
        return []

    lines = section_content.split("\n")
    tasks = []

    for line_number, line in enumerate(lines, start=1):
        is_task, is_complete = is_task_line(line)

        if is_task:
            # Calculate indentation level (count spaces before checkbox)
            leading_spaces = len(line) - len(line.lstrip())
            # Assume 2 spaces per indentation level
            indentation_level = leading_spaces // 2

            # Clean the task name
            task_name = clean_task_name(line)

            if task_name:  # Only add if we have a valid task name
                task_info = TaskInfo(
                    name=task_name,
                    is_complete=is_complete,
                    line_number=line_number,
                    indentation_level=indentation_level,
                )
                tasks.append(task_info)

    return tasks


def normalize_task_name(name: str) -> str:
    """Normalize task name for case-insensitive exact matching.

    Args:
        name: Task name to normalize

    Returns:
        Normalized task name (lowercase, normalized whitespace)
    """
    return WHITESPACE_PATTERN.sub(" ", name.strip().lower())


def _get_incomplete_tasks(content: str, exclude_meta_tasks: bool = False) -> list[str]:
    """Get list of incomplete task names from TASK_TRACKER.md content.

    Args:
        content: Full TASK_TRACKER.md content
        exclude_meta_tasks: If True, exclude meta-tasks like "Prepare git commit message"
                           and "All Step X tasks completed" (default: False)

    Returns:
        List of incomplete task names
    """
    # Find the Implementation Steps section
    section_content = _find_implementation_section(content)

    # Parse all tasks
    all_tasks = _parse_task_lines(section_content)

    # Filter for incomplete tasks
    incomplete_tasks = [task.name for task in all_tasks if not task.is_complete]

    # Optionally filter out meta-tasks
    if exclude_meta_tasks:
        meta_patterns = [
            r"prepare git commit message",
            r"all step \d+ tasks completed",
            r"all .* tasks completed",
        ]
        filtered = []
        for task in incomplete_tasks:
            task_lower = task.lower()
            is_meta = any(re.search(pattern, task_lower) for pattern in meta_patterns)
            if not is_meta:
                filtered.append(task)
        incomplete_tasks = filtered

    return incomplete_tasks


def get_incomplete_tasks(
    folder_path: str = "pr_info", exclude_meta_tasks: bool = False
) -> list[str]:
    """Get list of incomplete task names from Implementation Steps section.

    Args:
        folder_path: Path to folder containing TASK_TRACKER.md (default: "pr_info")
        exclude_meta_tasks: If True, exclude meta-tasks like "Prepare git commit message"
                           and "All Step X tasks completed" (default: False)

    Returns:
        List of incomplete task names
    """
    # Read the tracker file
    content = _read_task_tracker(folder_path)

    # Delegate to internal function
    return _get_incomplete_tasks(content, exclude_meta_tasks)


def _scan_steps(content: str) -> list[tuple[int, str, bool]]:
    """Return (number, cleaned title, done) per ``### Step N:`` header in ## Tasks.

    A step is done when no unchecked box follows its header before the next
    header. Meta tasks count as boxes, matching the implement prompt's rule of
    picking the first step with unchecked sub-tasks. A header without boxes
    is done. TaskTrackerSectionNotFoundError from the section lookup
    propagates unchanged.

    Args:
        content: Full TASK_TRACKER.md content

    Returns:
        One tuple per step header, in tracker order
    """
    section_content = _find_implementation_section(content)
    steps: list[tuple[int, str, bool]] = []

    for line in section_content.split("\n"):
        match = STEP_HEADER_PATTERN.match(line.strip())
        if match:
            steps.append((int(match.group(1)), clean_task_name(match.group(2)), True))
            continue
        is_task, is_complete = is_task_line(line)
        if is_task and not is_complete and steps:
            number, title, _ = steps[-1]
            steps[-1] = (number, title, False)

    return steps


def _current_step(content: str) -> tuple[int, int, str] | None:
    """Return (N, total, title) of the first step in ## Tasks with an unchecked box.

    Args:
        content: Full TASK_TRACKER.md content

    Returns:
        Tuple of (step number, number of step headers, cleaned step title),
        or None when no ``### Step N:`` section has an unchecked box
    """
    steps = _scan_steps(content)
    for number, title, done in steps:
        if not done:
            return number, len(steps), title
    return None


def get_incomplete_tasks_and_step(
    folder_path: str = "pr_info", exclude_meta_tasks: bool = False
) -> tuple[list[str], tuple[int, int, str] | None]:
    """Return the incomplete tasks and the current step from one tracker read.

    TaskTrackerFileNotFoundError and TaskTrackerSectionNotFoundError from the
    read and section lookup propagate unchanged.

    Args:
        folder_path: Path to folder containing TASK_TRACKER.md (default: "pr_info")
        exclude_meta_tasks: If True, exclude meta-tasks from the task list; the
            step lookup always counts them as unchecked boxes

    Returns:
        Tuple of (incomplete task names, (step number, total steps, step
        title) or None)
    """
    content = _read_task_tracker(folder_path)
    tasks = _get_incomplete_tasks(content, exclude_meta_tasks)
    return tasks, _current_step(content)


def get_step_states(folder_path: str = "pr_info") -> list[tuple[int, str, bool]]:
    """Read the tracker once and return (number, title, done) per step.

    Callers treat this as best-effort: TaskTrackerFileNotFoundError and
    TaskTrackerSectionNotFoundError propagate unchanged.

    Args:
        folder_path: Path to folder containing TASK_TRACKER.md (default: "pr_info")

    Returns:
        One (step number, cleaned title, done) tuple per ``### Step N:`` header
    """
    return _scan_steps(_read_task_tracker(folder_path))


def has_incomplete_work(folder_path: str = "pr_info") -> bool:
    """Check if there is any incomplete work in the task tracker.

    This is a simple yes/no check across all steps and tasks.

    Args:
        folder_path: Path to folder containing TASK_TRACKER.md (default: "pr_info")

    Returns:
        True if there are any incomplete tasks, False otherwise
    """
    incomplete_tasks = get_incomplete_tasks(folder_path)
    return len(incomplete_tasks) > 0


def get_task_counts(folder_path: str = "pr_info") -> tuple[int, int]:
    """Get total and completed task counts from TASK_TRACKER.md.

    Args:
        folder_path: Path to folder containing TASK_TRACKER.md

    Returns:
        Tuple of (total_tasks, completed_tasks)
    """
    content = _read_task_tracker(folder_path)
    section = _find_implementation_section(content)
    tasks = _parse_task_lines(section)
    total = len(tasks)
    completed = sum(1 for t in tasks if t.is_complete)
    return (total, completed)


def get_step_progress(
    folder_path: str = "pr_info",
) -> dict[str, dict[str, int | list[str]]]:
    """Get detailed progress information for each step.

    Returns a 2-tier hierarchy: steps (markdown headers) containing tasks (checkboxes).

    Args:
        folder_path: Path to folder containing TASK_TRACKER.md (default: "pr_info")

    Returns:
        Dictionary mapping step names to their progress info with keys
        ``total``, ``completed``, ``incomplete`` and ``incomplete_tasks``
    """
    # Read the tracker file
    content = _read_task_tracker(folder_path)

    # Find the Implementation Steps section
    section_content = _find_implementation_section(content)

    # Parse tasks and track step headers from markdown
    lines = section_content.split("\n")
    progress: dict[str, dict[str, int | list[str]]] = {}
    current_step_name: str | None = None
    current_step_tasks: list[TaskInfo] = []

    # Also parse all tasks to get TaskInfo objects
    all_tasks = _parse_task_lines(section_content)
    task_index = 0

    for line in lines:
        # Check if this is a step header (### Step N:)
        if line.strip().startswith("###"):
            # Save previous step if exists
            if current_step_name and current_step_tasks:
                _save_step_progress(progress, current_step_name, current_step_tasks)

            # Extract step name from header
            current_step_name = line.strip().lstrip("#").strip()
            current_step_tasks = []
        # Check if this line is a task checkbox, and add it to the current step
        elif (
            line.strip()
            and CHECKBOX_PATTERN.match(line.strip())
            and current_step_name
            and task_index < len(all_tasks)
        ):
            current_step_tasks.append(all_tasks[task_index])
            task_index += 1

    # Save last step
    if current_step_name and current_step_tasks:
        _save_step_progress(progress, current_step_name, current_step_tasks)

    return progress


def _save_step_progress(
    progress: dict[str, dict[str, int | list[str]]],
    step_name: str,
    tasks: list[TaskInfo],
) -> None:
    """Helper to save step progress information."""
    total = len(tasks)
    completed = sum(1 for t in tasks if t.is_complete)
    incomplete = total - completed
    incomplete_task_names = [t.name for t in tasks if not t.is_complete]

    progress[step_name] = {
        "total": total,
        "completed": completed,
        "incomplete": incomplete,
        "incomplete_tasks": incomplete_task_names,
    }


def is_task_done(task_name: str, folder_path: str = "pr_info") -> bool:
    """Check if specific task is marked as complete.

    Args:
        task_name: Name of task to check (case-insensitive exact match)
        folder_path: Path to folder containing TASK_TRACKER.md (default: "pr_info")

    Returns:
        True if task is complete ([x] or [X]), False if incomplete or not found
    """
    # Read the tracker file
    content = _read_task_tracker(folder_path)

    # Find the Implementation Steps section
    section_content = _find_implementation_section(content)

    # Parse all tasks
    all_tasks = _parse_task_lines(section_content)

    # Normalize the input task name for comparison
    normalized_input = normalize_task_name(task_name)

    # Find matching task using case-insensitive exact matching
    for task in all_tasks:
        normalized_task = normalize_task_name(task.name)
        if normalized_task == normalized_input:
            return task.is_complete

    # Task not found - return False
    return False


def validate_task_tracker(folder_path: str = "pr_info") -> None:
    """Validate TASK_TRACKER.md has required structure.

    Args:
        folder_path: Path to the folder containing TASK_TRACKER.md.

    Raises:
        TaskTrackerFileNotFoundError: If file doesn't exist.
        TaskTrackerSectionNotFoundError: If Tasks section is missing.
        TaskTrackerError: If no tasks are found.
    """
    content = _read_task_tracker(folder_path)
    section = _find_implementation_section(content)
    if not _parse_task_lines(section):
        raise TaskTrackerError("No tasks found in the Tasks section")
