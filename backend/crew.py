"""Crew assembly module coordinating split execution for HITL."""

from pathlib import Path
from typing import Any, List
from crewai import Crew, Process

from backend.agents.crew_agents import ResearchCrewAgents
from backend.tasks.crew_tasks import ResearchCrewTasks


class HierarchicalResearchCrew:
    """Coordinates the 5-agent pipeline in two phases for HITL."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.config_dir = base_dir / "backend" / "config"
        self.output_dir = base_dir / "output"
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.agents_factory = ResearchCrewAgents(self.config_dir)
        self.tasks_factory = ResearchCrewTasks(self.config_dir)

    def run_research_phase(self, topic: str) -> Any:
        """Runs the Planner, Searcher, Reader, and Critic agents."""
        planner = self.agents_factory.planner()
        searcher = self.agents_factory.searcher()
        reader = self.agents_factory.reader()
        critic = self.agents_factory.critic()

        t_planning = self.tasks_factory.planning_task(planner)
        t_search = self.tasks_factory.search_task(searcher, t_planning)
        t_reading = self.tasks_factory.reading_task(reader, t_search)
        t_critic = self.tasks_factory.critic_task(critic, t_search, t_reading)

        crew = Crew(
            agents=[planner, searcher, reader, critic],
            tasks=[t_planning, t_search, t_reading, t_critic],
            process=Process.sequential,
            verbose=True,
            memory=False,
            max_rpm=2,
        )
        return crew.kickoff(inputs={"topic": topic})

    def run_writing_phase(self, topic: str, approved_sources: str, output_file: str | None, special_instructions: str | None = None,
                          *, source_count: int | None = None, model: str | None = None) -> Any:
        """Runs the Writer agent using the dedicated report_writing_task from report_writing.yaml."""
        writer = self.agents_factory.writer(model)
        t_report = self.tasks_factory.report_writing_task(writer, output_file, source_count)

        instructions = special_instructions if special_instructions else "None"

        crew = Crew(
            agents=[writer],
            tasks=[t_report],
            process=Process.sequential,
            verbose=True,
            memory=False,
            max_rpm=2,
        )
        return crew.kickoff(inputs={
            "topic": topic,
            "approved_sources": approved_sources,
            "special_instructions": instructions
        })
