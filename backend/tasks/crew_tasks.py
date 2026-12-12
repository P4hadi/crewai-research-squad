"""Task definitions and inter-task context chaining."""

from pathlib import Path
from typing import Any, Dict
import yaml
from crewai import Agent, Task


def load_yaml_config(file_path: Path) -> Dict[str, Any]:
    with open(file_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


class ResearchCrewTasks:
    """Factory for configuring tasks and downstream context passing."""

    def __init__(self, config_dir: Path) -> None:
        self.config = load_yaml_config(config_dir / "tasks.yaml")
        self.report_config = load_yaml_config(config_dir / "report_writing.yaml")

    def planning_task(self, agent: Agent) -> Task:
        return Task(
            description=self.config["planning_task"]["description"],
            expected_output=self.config["planning_task"]["expected_output"],
            agent=agent,
        )

    def search_task(self, agent: Agent, planning_task: Task) -> Task:
        return Task(
            description=self.config["search_task"]["description"],
            expected_output=self.config["search_task"]["expected_output"],
            agent=agent,
            context=[planning_task],
        )

    def reading_task(self, agent: Agent, search_task: Task) -> Task:
        return Task(
            description=self.config["reading_task"]["description"],
            expected_output=self.config["reading_task"]["expected_output"],
            agent=agent,
            context=[search_task],
        )

    def critic_task(self, agent: Agent, search_task: Task, reading_task: Task) -> Task:
        return Task(
            description=self.config["critic_task"]["description"],
            expected_output=self.config["critic_task"]["expected_output"],
            agent=agent,
            context=[search_task, reading_task],
        )

    def writing_task(
        self,
        agent: Agent,
        planning_task: Task,
        critic_task: Task,
        output_file_path: str,
    ) -> Task:
        return Task(
            description=self.config["writing_task"]["description"],
            expected_output=self.config["writing_task"]["expected_output"],
            agent=agent,
            context=[planning_task, critic_task],
            output_file=output_file_path,
        )

    def report_writing_task(
        self,
        agent: Agent,
        output_file_path: str,
    ) -> Task:
        return Task(
            description=self.report_config["report_writing_task"]["description"],
            expected_output=self.report_config["report_writing_task"]["expected_output"],
            agent=agent,
            output_file=output_file_path,
        )
