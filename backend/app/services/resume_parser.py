"""Deterministic resume parsing for Phase 2.

The parser intentionally uses lightweight rules rather than an LLM.  It accepts
PDF and DOCX paths, normalizes a small, extensible skills taxonomy, and returns
the same fields persisted by :class:`app.models.resume.ResumeProfile`.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
SKILL_TAXONOMY: dict[str, tuple[str, ...]] = {
    "python": ("python",),
    "javascript": ("javascript", "ecmascript"),
    "typescript": ("typescript",),
    "java": ("java",),
    "c++": ("c++", "cpp"),
    "sql": ("sql",),
    "react": ("react", "reactjs", "react.js", "react js"),
    "fastapi": ("fastapi",),
    "django": ("django",),
    "flask": ("flask",),
    "node.js": ("node.js", "nodejs", "node js"),
    "postgresql": ("postgresql", "postgres"),
    "mongodb": ("mongodb", "mongo"),
    "docker": ("docker",),
    "kubernetes": ("kubernetes", "k8s"),
    "aws": ("aws", "amazon web services"),
    "azure": ("azure", "microsoft azure"),
    "machine learning": ("machine learning", "ml"),
    "data analysis": ("data analysis", "data analytics"),
    "pandas": ("pandas",),
    "numpy": ("numpy",),
    "tensorflow": ("tensorflow",),
    "pytorch": ("pytorch",),
    "git": ("git", "github", "git hub"),
    "html": ("html", "html5", "html 5"),
    "css": ("css", "css3", "css 3"),
    "redis": ("redis",),
    "rest api": ("rest api", "restful api", "rest"),
}

_NORMALIZATION = {
    "reactjs": "react",
    "react.js": "react",
    "react js": "react",
    "nodejs": "node.js",
    "node js": "node.js",
    "k8s": "kubernetes",
    "cpp": "c++",
    "postgres": "postgresql",
    "ml": "machine learning",
    "html5": "html",
    "html 5": "html",
    "css3": "css",
    "css 3": "css",
    "github": "git",
    "git hub": "git",
}
_SECTION_HEADINGS = re.compile(
    r"^\s*(projects?|work experience|professional experience|employment|"
    r"experience|work history|skills?|technical skills|technical proficiencies|"
    r"project experience|personal projects|academic projects|key projects|"
    r"project work|education|certifications?|achievements?|summary|profile|contact)\s*"
    r"[:|\-]?\s*$",
    re.IGNORECASE,
)
_PROJECT_HEADING = re.compile(r"^\s*(?:[-•*]\s*)?(?:project|projects?)\s*[:\-]?\s*(.*)$", re.I)
_PROJECT_SECTION_HEADINGS = {
    "project",
    "projects",
    "personal projects",
    "academic projects",
    "key projects",
    "project work",
}
_EXPERIENCE_SECTION_HEADINGS = {
    "experience",
    "work experience",
    "professional experience",
    "employment",
    "work history",
    "project experience",
}
_EXPERIENCE_PATTERNS = (
    re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*\+?\s*years?\s*(?:of\s+)?experience", re.I),
    re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*\+?\s*years?", re.I),
)
_YEAR_RANGE = re.compile(r"\b((?:19|20)\d{2})\s*(?:[-–—]|to)\s*((?:19|20)\d{2}|present|current)\b", re.I)
_INLINE_HEADINGS = re.compile(
    r"\b(project experience|personal projects|academic projects|key projects|projects?|"
    r"professional experience|work experience|technical skills|education)\b\s*:?|"
    r"\bexperience(?=\s*:)",
    re.I,
)


@dataclass(slots=True)
class ResumeProfileData:
    """Structured output corresponding to the persisted ``ResumeProfile`` fields."""

    skills: list[str]
    candidate_name: str | None
    experience_years: float | None
    experience: list[str]
    projects: list[str]
    education: list[str]
    domain_tags: list[str]

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready representation."""
        return asdict(self)


def _clean_text(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.replace("\x00", "").replace("\ufb01", "fi")).strip()


def _normalize_resume_text(text: str) -> str:
    """Make headings detectable when PDF extraction places them inline."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _INLINE_HEADINGS.sub(lambda match: f"\n{match.group(0).strip()}\n", text)
    return "\n".join(_clean_text(line) for line in text.splitlines() if _clean_text(line))


def normalize_skill(skill: str) -> str:
    """Normalize spelling and common aliases to a canonical taxonomy key."""
    value = re.sub(r"\s+", " ", skill.casefold().strip())
    value = value.strip(" \t\r\n.,;:!?()[]{}\"'`")
    return _NORMALIZATION.get(value, value)


def match_skills(text: str, taxonomy: dict[str, tuple[str, ...]] | None = None) -> list[str]:
    """Find canonical skills using word-boundary keyword matching."""
    taxonomy = taxonomy or SKILL_TAXONOMY
    lowered = text.casefold()
    found: list[str] = []
    for canonical, aliases in taxonomy.items():
        if any(re.search(r"(?<![\w+#])" + re.escape(alias.casefold()) + r"(?![\w+#])", lowered) for alias in aliases):
            found.append(normalize_skill(canonical))
    return sorted(set(found))


def extract_experience_years(text: str) -> float | None:
    """Extract an explicit ``N years`` claim, preferring the largest claim."""
    matches: list[str] = []
    for pattern in _EXPERIENCE_PATTERNS:
        matches.extend(pattern.findall(text))
    if matches:
        return max(float(value) for value in matches)

    ranges = []
    current_year = 2026
    for start, end in _YEAR_RANGE.findall(text):
        end_year = current_year if end.casefold() in {"present", "current"} else int(end)
        ranges.append(max(0.0, float(end_year - int(start))))
    return max(ranges) if ranges else None


def extract_projects(text: str) -> list[str]:
    """Extract concise project descriptions from a Projects section."""
    return extract_sections(text)[1][:20]


def extract_education(text: str) -> list[str]:
    """Extract entries from an Education section without inferring credentials."""
    return extract_sections(text)[2][:20]


def extract_sections(text: str) -> tuple[list[str], list[str], list[str]]:
    """Separate work experience, projects, and education section contents."""
    lines = [_clean_text(line) for line in text.splitlines()]
    experience: list[str] = []
    projects: list[str] = []
    education: list[str] = []
    section: str | None = None
    for line in lines:
        if not line:
            continue
        heading = _SECTION_HEADINGS.match(line)
        if heading:
            heading_name = heading.group(1).casefold().strip()
            if heading_name in _PROJECT_SECTION_HEADINGS:
                section = "projects"
            elif heading_name in _EXPERIENCE_SECTION_HEADINGS:
                section = "experience"
            elif heading_name in {"education", "certifications", "certification"}:
                section = "education"
            else:
                section = None
            continue
        if section in {"experience", "projects", "education"}:
            candidate = re.sub(r"^[-•*]\s*", "", line).strip()
            if not candidate:
                continue
            project_heading = _PROJECT_HEADING.match(candidate)
            value = project_heading.group(1).strip() if project_heading and project_heading.group(1).strip() else candidate
            if section == "experience":
                experience.append(value)
            elif section == "projects":
                projects.append(value)
            else:
                education.append(value)
    return experience[:20], projects[:20], education[:20]


def _extract_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_docx(path: Path) -> str:
    from docx import Document

    document = Document(path)
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        paragraphs.extend(cell.text for row in table.rows for cell in row.cells)
    return "\n".join(paragraphs)


def extract_text(path: str | Path) -> str:
    """Read text from a supported resume file."""
    file_path = Path(path)
    suffix = file_path.suffix.casefold()
    if suffix == ".pdf":
        return _extract_pdf(file_path)
    if suffix == ".docx":
        return _extract_docx(file_path)
    raise ValueError(f"Unsupported resume format: {file_path.suffix or '<none>'}; expected .pdf or .docx")


def parse_resume_text(text: str) -> ResumeProfileData:
    """Parse already-extracted text, useful for callers and unit tests."""
    text = _normalize_resume_text(text)
    skills = match_skills(text)
    domains: set[str] = set()
    if any(skill in skills for skill in ("react", "javascript", "typescript", "html", "css")):
        domains.update({"frontend", "web"})
    if any(skill in skills for skill in ("fastapi", "django", "flask", "node.js", "rest api")):
        domains.add("backend")
    if any(skill in skills for skill in ("postgresql", "mongodb", "redis", "sql")):
        domains.add("databases")
    if any(skill in skills for skill in ("aws", "azure", "docker", "kubernetes")):
        domains.add("cloud and devops")
    if any(skill in skills for skill in ("machine learning", "data analysis", "pandas", "numpy", "tensorflow", "pytorch")):
        domains.add("data and machine learning")
    return ResumeProfileData(
        skills=skills,
        candidate_name=extract_candidate_name(text),
        experience_years=extract_experience_years(text),
        experience=extract_sections(text)[0],
        projects=extract_sections(text)[1],
        education=extract_sections(text)[2],
        domain_tags=sorted(domains),
    )


def extract_candidate_name(text: str) -> str | None:
    """Return a conservative first-line name candidate, or None when ambiguous."""
    for raw_line in text.replace("\r", "\n").splitlines():
        line = _clean_text(raw_line).strip("|•- ")
        if not line:
            continue
        if len(line) > 80 or "@" in line or re.search(r"https?://|www\.|\d{4,}", line, re.I):
            continue
        if len(re.findall(r"[A-Za-z][A-Za-z'-]*", line)) < 2:
            continue
        if re.search(r"\b(resume|curriculum vitae|skills|experience|education|projects?)\b", line, re.I):
            continue
        return line[:120]
    return None


def parse_resume(path: str | Path) -> ResumeProfileData:
    """Extract and parse a PDF or DOCX resume."""
    return parse_resume_text(extract_text(path))


class ResumeParser:
    """Object-oriented facade for applications that prefer dependency injection."""

    def __init__(self, taxonomy: dict[str, tuple[str, ...]] | None = None) -> None:
        self.taxonomy = taxonomy or SKILL_TAXONOMY

    def parse(self, path: str | Path) -> ResumeProfileData:
        text = extract_text(path)
        profile = parse_resume_text(text)
        if self.taxonomy is not SKILL_TAXONOMY:
            profile.skills = match_skills(text, self.taxonomy)
        return profile
