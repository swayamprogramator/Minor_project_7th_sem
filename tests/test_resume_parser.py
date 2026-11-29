"""Phase 2 parser tests using three synthetic resume variants."""

from pathlib import Path

import pytest

from app.services.resume_parser import (
    extract_experience_years,
    extract_projects,
    match_skills,
    parse_resume,
    parse_resume_text,
)

RESUMES = [
    """Alex Doe
Skills: Python, FastAPI, PostgreSQL, Docker
Experience: 5 years building APIs.
Projects:
- Hiring API: Built a FastAPI service with PostgreSQL.
- Deployments: Containerized services with Docker.
Education: BSc Computer Science""",
    """Sam Lee
Technical Skills: JavaScript, ReactJS, Node.js, AWS
Professional Experience: 2.5 years
Projects:
Portfolio: ReactJS dashboard hosted on AWS.
Education: BEng Software Engineering""",
    """Priya Shah
Skills: Python, ML, SQL, Kubernetes
Work Experience: 7+ years
Projects:
- Forecasting: Machine learning model for sales data analysis.
Education: MSc Data Science""",
]


def test_three_synthetic_resumes_extract_structured_profiles() -> None:
    profiles = [parse_resume_text(resume) for resume in RESUMES]

    assert profiles[0].experience_years == 5.0
    assert profiles[0].candidate_name == "Alex Doe"
    assert profiles[0].experience
    assert {"python", "fastapi", "postgresql", "docker"} <= set(profiles[0].skills)
    assert profiles[1].experience_years == 2.5
    assert {"javascript", "react", "node.js", "aws"} <= set(profiles[1].skills)
    assert profiles[2].experience_years == 7.0
    assert {"python", "machine learning", "sql", "kubernetes"} <= set(profiles[2].skills)
    assert all(profile.projects for profile in profiles)


def test_keyword_matching_normalizes_aliases_without_substring_false_positives() -> None:
    skills = match_skills("ReactJS, k8s, postgres, ML; javascript is used.")

    assert skills == ["javascript", "kubernetes", "machine learning", "postgresql", "react"]
    assert "java" not in match_skills("We use JavaScript only.")
    assert match_skills("React.js, HTML5, CSS3, GitHub") == ["css", "git", "html", "react"]


@pytest.mark.parametrize("label,canonical", [
    (" Python. ", "python"), ("NUMPY,", "numpy"), ("CSS 3", "css"),
    ("GitHub", "git"), ("HTML5", "html"), ("React.js", "react"),
    ("react JS", "react"), ("git hub", "git"), ("html 5", "html"),
])
def test_skill_label_normalization_handles_punctuation_case_and_aliases(label, canonical):
    from app.services.resume_parser import normalize_skill

    assert normalize_skill(label) == canonical


def test_domains_are_based_on_related_skills_not_python_alone() -> None:
    backend = parse_resume_text("Skills: Python, FastAPI, PostgreSQL")
    frontend = parse_resume_text("Skills: JavaScript, React.js, HTML5, CSS3")
    machine_learning = parse_resume_text("Skills: Python, Pandas, NumPy, Machine Learning")

    assert backend.domain_tags == ["backend", "databases"]
    assert frontend.domain_tags == ["frontend", "web"]
    assert machine_learning.domain_tags == ["data and machine learning"]


def test_experience_and_projects_are_lightweight_and_tolerant() -> None:
    assert extract_experience_years("More than 3 years, with 1 year as a lead.") == 3.0
    assert extract_experience_years("Professional Experience: 4+ years of experience") == 4.0
    assert extract_experience_years("Student developer") is None
    assert extract_projects("Projects:\n- Alpha platform\n- Beta migration\nSkills:\nPython") == [
        "Alpha platform",
        "Beta migration",
    ]


def test_realistic_uppercase_resume_sections_are_extracted() -> None:
    profile = parse_resume_text(
        """TEJAS KUMAR
        PROFESSIONAL EXPERIENCE
        Software Engineer | 4+ years of experience
        PROJECTS
        Resume Analyzer
        Built a Python and FastAPI application.
        Voice Interview Platform
        Built a React application.
        EDUCATION
        B.Tech Computer Science
        """
    )

    assert profile.experience_years == 4.0
    assert profile.experience == ["Software Engineer | 4+ years of experience"]
    assert profile.projects == [
        "Resume Analyzer",
        "Built a Python and FastAPI application.",
        "Voice Interview Platform",
        "Built a React application.",
    ]


def test_pdf_inline_headings_and_date_ranges_are_extracted() -> None:
    profile = parse_resume_text(
        "TEJAS KUMAR PROFESSIONAL EXPERIENCE 2021 - 2024 Software Engineer "
        "PROJECT EXPERIENCE Personal Projects Resume Analyzer Built a Python application. "
        "EDUCATION B.Tech Computer Science"
    )

    assert profile.experience_years == 3.0
    assert profile.experience == ["2021 - 2024 Software Engineer"]
    assert profile.projects == ["Resume Analyzer Built a Python application."]


def test_project_experience_heading_does_not_store_employment_as_project() -> None:
    profile = parse_resume_text(
        """PROFESSIONAL EXPERIENCE
        Software Engineer at Example Corp
        PROJECT EXPERIENCE
        Personal Projects
        Resume Analyzer
        EDUCATION
        B.Tech Computer Science
        """
    )

    assert profile.experience == ["Software Engineer at Example Corp"]
    assert profile.projects == ["Resume Analyzer"]
    assert "Software Engineer at Example Corp" not in profile.projects


def test_docx_and_pdf_file_parsing(tmp_path: Path) -> None:
    docx = pytest.importorskip("docx")
    fitz = pytest.importorskip("fitz")
    docx_path = tmp_path / "synthetic.docx"
    document = docx.Document()
    for line in RESUMES[0].splitlines():
        document.add_paragraph(line)
    document.save(docx_path)
    assert parse_resume(docx_path).experience_years == 5.0

    pdf_path = tmp_path / "synthetic.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), RESUMES[1])
    pdf.save(pdf_path)
    pdf.close()
    assert parse_resume(pdf_path).experience_years == 2.5
