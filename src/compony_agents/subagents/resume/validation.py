"""Resume-specific business validation shared by parsing and persistence."""

from compony_agents.subagents.resume.models import ResumeCreate


def validate_resume_business_rules(resume: ResumeCreate) -> list[str]:
    errors = []
    if not resume.email and not resume.phone:
        errors.append("At least one of email or phone must be extracted.")
    return errors
