import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { useState } from "react";
import "./styles.css";

function Page({ title, children }) {
  return (
    <main>
      <h1>{title}</h1>
      {children}
    </main>
  );
}

function UploadPage() {
  const [file, setFile] = useState(null);
  const [profile, setProfile] = useState(null);
  const [error, setError] = useState("");
  const [isUploading, setIsUploading] = useState(false);
  const [questions, setQuestions] = useState([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [candidateInfo, setCandidateInfo] = useState(null);

  async function handleSubmit(event) {
    event.preventDefault();
    if (!file) {
      setError("Choose a PDF or DOCX resume first.");
      return;
    }

    setError("");
    setProfile(null);
    setIsUploading(true);
    const formData = new FormData();
    formData.append("file", file);
    try {
      const response = await fetch("/api/resume/upload", {
        method: "POST",
        body: formData,
      });
      const body = await response.json();
      if (!response.ok) {
        throw new Error(body.detail || "Resume upload failed.");
      }
      setProfile(body);
      setCandidateInfo({ candidate_id: body.candidate_id, session_id: body.session_id });
      setQuestions([]);
    } catch (uploadError) {
      setError(uploadError.message);
    } finally {
      setIsUploading(false);
    }
  }

  return (
    <Page title="Upload your resume">
      <p>Upload a PDF or DOCX resume to extract your skills and experience.</p>
      <form className="upload-form" onSubmit={handleSubmit}>
        <label htmlFor="resume-file">Resume file</label>
        <input
          id="resume-file"
          type="file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(event) => {
            setFile(event.target.files[0] || null);
            setError("");
          }}
        />
        <button type="submit" disabled={isUploading}>
          {isUploading ? "Extracting..." : "Upload resume"}
        </button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      {profile && (
        <section className="profile" aria-live="polite">
          <h2>Extracted profile</h2>
          <div className="profile-grid">
            <div><strong>File</strong><span>{profile.filename}</span></div>
            <div><strong>Experience</strong><span>{profile.experience_years ?? "Not detected"} years</span></div>
            <div className="profile-wide">
              <strong>Work experience</strong>
              {profile.experience.length > 0 ? (
                <ul>{profile.experience.map((item) => <li key={item}>{item}</li>)}</ul>
              ) : (
                <span>No work experience section detected.</span>
              )}
            </div>
            <div><strong>Skills</strong><span>{profile.skills.join(", ") || "None detected"}</span></div>
            <div><strong>Domains</strong><span>{profile.domain_tags.join(", ") || "None detected"}</span></div>
            <div className="profile-wide">
              <strong>Projects</strong>
              {profile.projects.length > 0 ? (
                <ul>{profile.projects.map((project) => <li key={project}>{project}</li>)}</ul>
              ) : (
                <span>No projects detected.</span>
              )}
            </div>
          </div>
          <p className="next-step">Candidate saved. Candidate ID: {profile.candidate_id} · Interview session: {profile.session_id}</p>
          <button type="button" disabled={isGenerating} onClick={async () => {
            setIsGenerating(true); setError("");
            try {
              const response = await fetch("/api/interview/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...candidateInfo, count: 5 }) });
              const body = await response.json();
              if (!response.ok) throw new Error(body.detail || "Question generation failed.");
              setQuestions(body.questions || []);
            } catch (generationError) { setError(generationError.message); }
            finally { setIsGenerating(false); }
          }}>{isGenerating ? "Generating..." : "Generate personalized interview questions"}</button>
          {questions.length > 0 && <div className="profile-wide"><h3>Generated interview questions</h3><ol>{questions.map((q) => <li key={q.id}><strong>{q.difficulty}</strong>: {q.question}</li>)}</ol><small>Demo generator currently active; connect the fine-tuned local model for model-based generation.</small></div>}
        </section>
      )}
    </Page>
  );
}

function InterviewPage() {
  return <Page title="Interview"><p>Voice interview will be implemented in Phase 5.</p></Page>;
}

function ReportPage() {
  return <Page title="Interview report"><p>Report generation will be implemented in Phase 5.</p></Page>;
}

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/interview/:sessionId" element={<InterviewPage />} />
        <Route path="/report/:sessionId" element={<ReportPage />} />
        <Route path="*" element={<UploadPage />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
