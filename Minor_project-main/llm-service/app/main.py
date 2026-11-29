"""Local interview-question generation service. Replace demo generator with fine-tuned model inference."""
from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="Interview LLM Service", version="0.2.0")

class QuestionRequest(BaseModel):
    skills: list[str] = []
    projects: list[str] = []
    experience: list[str] = []
    domains: list[str] = []
    count: int = Field(default=5, ge=1, le=10)

@app.get("/health", tags=["health"])
def health():
    return {"status": "ok", "service": "llm-service", "mode": "demo-generator"}

@app.post("/generate-questions", tags=["generation"])
def generate_questions(request: QuestionRequest):
    skills = request.skills or ["problem solving"]
    projects = request.projects
    questions = []
    templates = [
        (f"Explain how you have used {skills[0]} in a practical project. What challenges did you face?", "medium"),
        (f"How would you compare {skills[min(1, len(skills)-1)]} with another tool or approach you know?", "medium"),
        (f"Describe a difficult technical decision you made and how you validated the result.", "medium"),
        (f"How would you debug a performance or correctness issue in a system built with {skills[0]}?", "hard"),
        (f"What would you improve in your most relevant project, and how would you measure the improvement?", "hard"),
        (f"Explain the core concepts behind {skills[min(2, len(skills)-1)]} and give a real-world use case.", "easy"),
    ]
    if projects:
        templates.insert(0, (f"Walk me through your project: {projects[0]}. What was your individual contribution?", "medium"))
    for i in range(request.count):
        question, difficulty = templates[i % len(templates)]
        questions.append({"question": question, "difficulty": difficulty, "expected_concepts": skills[:4]})
    return {"questions": questions, "generator": "local-demo-template", "not_fine_tuned": True}
