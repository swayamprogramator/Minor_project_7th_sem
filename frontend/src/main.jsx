import React, { createContext, StrictMode, useContext, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Outlet, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { nextQuestionIndex, previousQuestionIndex } from "./interviewNavigation.js";
import { protectedRouteState, validateAuthForm } from "./authHelpers.js";
import "./styles.css";

const API = "/api";
let csrfToken = "";
const AuthContext = createContext(null);

async function requestJson(path, options) {
  const method = (options?.method || "GET").toUpperCase();
  const headers = new Headers(options?.headers || {});
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && csrfToken) headers.set("X-CSRF-Token", csrfToken);
  const response = await fetch(`${API}${path}`, { credentials: "include", ...options, headers });
  const body = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/auth/me" && path !== "/auth/login" && typeof window !== "undefined") {
    window.dispatchEvent(new Event("resume-auth-expired"));
  }
  if (!response.ok) {
    const detail = typeof body.detail === "string"
      ? body.detail
      : Array.isArray(body.detail)
        ? body.detail.map((item) => {
          if (!item || typeof item.msg !== "string") return "";
          const location = Array.isArray(item.loc) ? item.loc.slice(1).join(".") : "";
          return location ? `${location}: ${item.msg}` : item.msg;
        }).filter(Boolean).join(" ") || "The request could not be completed."
        : "The request could not be completed.";
    throw new Error(detail);
  }
  if (typeof body.csrf_token === "string") csrfToken = body.csrf_token;
  return body;
}

function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [status, setStatus] = useState("loading");
  useEffect(() => {
    let active = true;
    const expire = () => { if (active) { setUser(null); setStatus("ready"); } };
    window.addEventListener("resume-auth-expired", expire);
    requestJson("/auth/csrf")
      .then(() => requestJson("/auth/me"))
      .then((current) => { if (active) { setUser(current); setStatus("ready"); } })
      .catch(() => { if (active) { setUser(null); setStatus("ready"); } });
    return () => { active = false; window.removeEventListener("resume-auth-expired", expire); };
  }, []);

  async function signIn(email, password) {
    const result = await requestJson("/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) });
    setUser(result.user);
    return result.user;
  }

  async function signUp(fullName, email, password) {
    const result = await requestJson("/auth/register", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ full_name: fullName, email, password }) });
    setUser(result.user);
    return result.user;
  }

  async function signOut() {
    await requestJson("/auth/logout", { method: "POST" });
    setUser(null);
  }

  async function saveAccount(fullName) {
    const result = await requestJson("/auth/me", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ full_name: fullName }) });
    setUser(result);
    return result;
  }

  return <AuthContext.Provider value={{ user, status, signIn, signUp, signOut, saveAccount }}>{children}</AuthContext.Provider>;
}

function useAuth() { return useContext(AuthContext); }

function Page({ title, eyebrow, description, actions, children }) {
  return <section className="page-content">
    <div className="page-heading">
      <div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h1>{title}</h1>{description && <p className="page-description">{description}</p>}</div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
    {children}
  </section>;
}

function AuthPage({ mode }) {
  const registering = mode === "register";
  const { user, status, signIn, signUp } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [form, setForm] = useState({ fullName: "", email: "", password: "", confirmation: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (status === "loading") return <main className="auth-screen"><div className="loading-card"><span className="spinner" />Restoring your secure session…</div></main>;
  if (user) return <Navigate to="/" replace />;
  async function submit(event) {
    event.preventDefault();
    const validation = validateAuthForm({ ...form, mode });
    if (validation) return setError(validation);
    setBusy(true);
    setError("");
    try {
      if (registering) await signUp(form.fullName, form.email, form.password);
      else await signIn(form.email, form.password);
      navigate(location.state?.from || "/", { replace: true });
    } catch (submitError) { setError(submitError.message); }
    finally { setBusy(false); }
  }
  return <main className="auth-screen">
    <section className="auth-card">
      <Link to="/login" className="brand-lockup"><span className="brand-mark">P</span><span>Practice<span className="brand-light">Room</span></span></Link>
      <p className="eyebrow">RESUME INTERVIEW WORKSPACE</p>
      <h1>{registering ? "Create your account" : "Welcome back"}</h1>
      <p className="muted">{registering ? "Build a private workspace for your interview preparation." : "Sign in to continue your interview preparation."}</p>
      {error && <p className="error-banner" role="alert">{error}</p>}
      <form className="auth-form" onSubmit={submit}>
        {registering && <label>Full name<input autoComplete="name" value={form.fullName} maxLength={120} onChange={(event) => setForm({ ...form, fullName: event.target.value })} /></label>}
        <label>Email address<input type="email" autoComplete="email" value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} /></label>
        <label>Password<input type="password" autoComplete={registering ? "new-password" : "current-password"} value={form.password} onChange={(event) => setForm({ ...form, password: event.target.value })} /></label>
        {registering && <label>Confirm password<input type="password" autoComplete="new-password" value={form.confirmation} onChange={(event) => setForm({ ...form, confirmation: event.target.value })} /></label>}
        {registering && <small className="muted">Use at least 12 characters. Your password is protected with Argon2 hashing.</small>}
        <button className="primary-button full-width" type="submit" disabled={busy}>{busy ? "Please wait…" : registering ? "Create account" : "Sign in"}</button>
      </form>
      <p className="auth-switch">{registering ? "Already have an account?" : "New to PracticeRoom?"} <Link to={registering ? "/login" : "/register"}>{registering ? "Sign in" : "Create an account"}</Link></p>
      <p className="auth-privacy">Your resume and interview history are private to your account.</p>
    </section>
  </main>;
}

function ProtectedLayout() {
  const { user, status } = useAuth();
  const location = useLocation();
  const access = protectedRouteState(status, user, `${location.pathname}${location.search}`);
  if (access.kind === "loading") return <main className="auth-screen"><div className="loading-card"><span className="spinner" />Restoring your secure session…</div></main>;
  if (access.kind === "redirect") return <Navigate to={access.to} replace state={{ from: access.from }} />;
  return <AppShell />;
}

const NAV_ITEMS = [
  ["Overview", "/", "grid"], ["My resumes", "/resumes", "file"], ["Prepare interview", "/prepare", "spark"],
  ["Interview history", "/history", "clock"], ["Performance", "/performance", "chart"],
  ["Learning roadmap", "/roadmap", "book"], ["Settings", "/settings", "settings"],
];

function AppShell() {
  const { user, signOut } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [error, setError] = useState("");
  const location = useLocation();
  async function logout() {
    setError("");
    try { await signOut(); }
    catch (logoutError) { setError(logoutError.message); }
  }
  return <div className="app-shell">
    {menuOpen && <button className="mobile-scrim" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
    <aside className={`sidebar ${menuOpen ? "sidebar-open" : ""}`}>
      <Link to="/" className="brand-lockup" onClick={() => setMenuOpen(false)}><span className="brand-mark">P</span><span>Practice<span className="brand-light">Room</span></span></Link>
      <p className="nav-label">WORKSPACE</p>
      <nav className="side-nav" aria-label="Main navigation">{NAV_ITEMS.map(([label, to, icon]) => <Link key={to} to={to} onClick={() => setMenuOpen(false)} className={`nav-link ${location.pathname === to || (to !== "/" && location.pathname.startsWith(to)) ? "nav-active" : ""}`}><NavIcon name={icon} /><span>{label}</span></Link>)}</nav>
      <div className="sidebar-bottom"><div className="privacy-note"><span className="privacy-dot" /><span>Your workspace is private</span></div><small>Interview preparation workspace</small></div>
    </aside>
    <div className="app-main">
      <header className="topbar">
        <button className="icon-button mobile-menu-button" aria-label="Open navigation" onClick={() => setMenuOpen(true)}><NavIcon name="menu" /></button>
        <div className="topbar-context"><span className="topbar-kicker">CANDIDATE WORKSPACE</span><span className="topbar-divider">/</span><span>Personal development</span></div>
        <details className="account-menu" open={accountOpen} onToggle={(event) => setAccountOpen(event.currentTarget.open)}>
          <summary><span className="avatar">{user?.full_name?.slice(0, 1).toUpperCase() || "C"}</span><span className="account-name">{user?.full_name}</span><span className="chevron">⌄</span></summary>
          {accountOpen && <div className="account-popover"><strong>{user?.full_name}</strong><small>{user?.email}</small><Link to="/settings" onClick={() => setAccountOpen(false)}>Account settings</Link><button type="button" onClick={logout}>Sign out</button></div>}
        </details>
      </header>
      {error && <div className="shell-error" role="alert">{error}</div>}
      <Outlet />
      <footer className="app-footer">AI-generated coaching feedback is for practice and is not a hiring decision.</footer>
    </div>
  </div>;
}

function NavIcon({ name }) {
  const paths = {
    grid: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
    file: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h8" /></>,
    spark: <><path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z" /><path d="m19 15 .9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15Z" /></>,
    clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
    chart: <><path d="M4 19V5M4 19h17" /><path d="m7 15 4-4 3 2 5-6" /></>,
    book: <><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 0 4 22z" /><path d="M4 5.5v14A2.5 2.5 0 0 1 6.5 17H20" /></>,
    settings: <><circle cx="12" cy="12" r="3" /><path d="m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.6a7 7 0 0 1-1.8 1l-.3 1.8h-2.8l-.3-1.8a7 7 0 0 1-1.8-1l-1.7.6-1.4-2.4L7.1 15a7 7 0 0 1 0-2l-1.4-1.1 1.4-2.4 1.7.6a7 7 0 0 1 1.8-1l.3-1.8h2.8l.3 1.8a7 7 0 0 1 1.8 1l1.7-.6 1.4 2.4-1.4 1.1a7 7 0 0 1-.1 2Z" /></>,
    menu: <><path d="M4 6h16M4 12h16M4 18h16" /></>,
    arrow: <><path d="M5 12h14M13 6l6 6-6 6" /></>,
  };
  return <svg className="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] || paths.grid}</svg>;
}

function DashboardPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { requestJson("/dashboard").then(setData).catch((loadError) => setError(loadError.message)); }, []);
  if (error) return <Page title="Overview"><p className="error-banner" role="alert">{error}</p></Page>;
  if (!data) return <Page title="Overview"><LoadingState label="Loading your workspace…" /></Page>;
  const summary = data.summary;
  const firstName = data.user.full_name.split(/\s+/)[0];
  return <Page eyebrow="OVERVIEW" title={`Good to see you, ${firstName}`} description="Your preparation workspace, all in one place." actions={<Link className="primary-button" to="/prepare"><NavIcon name="spark" /> Prepare an interview</Link>}>
    <section className="welcome-panel"><div><span className="welcome-icon"><NavIcon name="spark" /></span><div><h2>Make your next interview count.</h2><p>Practice against your resume or tailor questions to a role you’re targeting.</p></div></div><Link to="/prepare" className="text-link">Start preparing <NavIcon name="arrow" /></Link></section>
    <div className="stat-grid">
      <StatCard label="Resumes" value={summary.resume_count} caption={summary.resume_count === 1 ? "Profile ready to use" : "Profiles in your workspace"} icon="file" />
      <StatCard label="Interviews" value={summary.interview_count} caption={`${summary.completed_interview_count} completed`} icon="clock" />
      <StatCard label="Average score" value={summary.average_score == null ? "—" : `${summary.average_score}/10`} caption={summary.average_score == null ? "Complete an interview to get a score" : "Across completed reports"} icon="chart" />
    </div>
    <section className="content-section"><div className="section-heading"><div><p className="eyebrow">YOUR ACTIVITY</p><h2>Recent interviews</h2></div><Link to="/history" className="text-link">View history <NavIcon name="arrow" /></Link></div>
      {data.recent_interviews.length ? <InterviewList items={data.recent_interviews} /> : <EmptyState icon="clock" title="Your interview history starts here" text="Prepare a resume-based or job-targeted interview to see your progress here." action={<Link className="secondary-button" to="/prepare">Prepare your first interview</Link>} />}
    </section>
  </Page>;
}

function StatCard({ label, value, caption, icon }) {
  return <article className="stat-card"><span className="stat-icon"><NavIcon name={icon} /></span><span className="stat-label">{label}</span><strong className="stat-value">{value}</strong><span className="stat-caption">{caption}</span></article>;
}

function LoadingState({ label = "Loading…" }) { return <div className="loading-inline"><span className="spinner" />{label}</div>; }

function EmptyState({ icon = "file", title, text, action }) {
  return <div className="empty-state"><span className="empty-icon"><NavIcon name={icon} /></span><h3>{title}</h3><p>{text}</p>{action}</div>;
}

function InterviewList({ items }) {
  return <div className="interview-list">{items.map((item) => <InterviewRow key={item.session_id} item={item} />)}</div>;
}

function InterviewRow({ item }) {
  const setupOnly = item.status !== "completed" && item.question_count === 0;
  const target = setupOnly ? `/prepare?candidate_id=${item.candidate_id}&session_id=${item.session_id}` : `/interview/${item.session_id}`;
  return <article className="interview-row"><span className="row-icon"><NavIcon name="file" /></span><div className="row-primary"><strong>{item.job_role || "Resume-based interview"}</strong><span>{item.profile_name} · {item.resume_name}</span></div><span className={`status-pill ${item.status === "completed" ? "status-complete" : "status-active"}`}>{item.status === "completed" ? "Completed" : setupOnly ? "Not started" : "In progress"}</span><span className="row-date">{item.started_at ? new Date(item.started_at).toLocaleDateString() : "—"}</span>{item.overall_score != null && <span className="row-score">{item.overall_score}/10</span>}{item.report_available ? <Link className="row-action" to={`/report/${item.session_id}`}>Report <NavIcon name="arrow" /></Link> : <Link className="row-action" to={target}>{setupOnly ? "Prepare" : "Continue"} <NavIcon name="arrow" /></Link>}</article>;
}

function ResumesPage() {
  const [resumes, setResumes] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [uploadFile, setUploadFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [uploadSession, setUploadSession] = useState(null);
  const [loadingError, setLoadingError] = useState("");
  async function loadResumes() {
    try { const result = await requestJson("/resumes"); setResumes(result.items); }
    catch (error) { setLoadingError(error.message); }
  }
  useEffect(() => { loadResumes(); }, []);
  const selected = resumes?.find((item) => item.candidate_id === selectedId) || resumes?.[0] || null;
  async function upload(event) {
    event.preventDefault(); setUploadError("");
    if (!uploadFile) return setUploadError("Choose a PDF or DOCX resume first.");
    if (uploadFile.size > 10 * 1024 * 1024) return setUploadError("The resume must be 10 MB or smaller.");
    setUploading(true);
    const form = new FormData(); form.append("file", uploadFile);
    try {
      const result = await requestJson("/resume/upload", { method: "POST", body: form });
      setUploadSession(result);
      setSelectedId(result.candidate_id);
      setUploadFile(null);
      await loadResumes();
    } catch (error) { setUploadError(error.message); }
    finally { setUploading(false); }
  }
  return <Page eyebrow="RESUME LIBRARY" title="My resumes" description="Review and correct extracted details before you use a profile for interview preparation." actions={<Link className="primary-button" to="/prepare">Prepare interview</Link>}>
    <section className="upload-card"><div className="section-heading"><div><h2>Add a resume</h2><p>PDF or DOCX · up to 10 MB</p></div><span className="subtle-badge">Private to your account</span></div><form className="resume-upload-form" onSubmit={upload}><label className="file-picker"><NavIcon name="file" /><span>{uploadFile?.name || "Choose a resume file"}</span><input aria-label="Resume file" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={(event) => { setUploadFile(event.target.files[0] || null); setUploadError(""); setUploadSession(null); }} /></label><button className="secondary-button" type="submit" disabled={uploading}>{uploading ? "Extracting profile…" : "Upload resume"}</button></form>{uploading && <p className="inline-note">Extracting text and profile details from your file…</p>}{uploadError && <p className="error-banner" role="alert">{uploadError}</p>}{uploadSession && <div className="success-banner" role="status">Resume saved. Review its profile, then <Link to={`/prepare?candidate_id=${uploadSession.candidate_id}&session_id=${uploadSession.session_id}`}>prepare an interview from this upload</Link>.</div>}</section>
    {loadingError && <p className="error-banner" role="alert">{loadingError}</p>}
    {resumes === null ? <LoadingState label="Loading your resumes…" /> : resumes.length === 0 ? <EmptyState title="No resumes yet" text="Upload a resume to create your first editable candidate profile." /> : <div className="resume-layout"><div className="resume-list">{resumes.map((item) => <button key={item.candidate_id} className={`resume-list-item ${selected?.candidate_id === item.candidate_id ? "resume-selected" : ""}`} onClick={() => { setSelectedId(item.candidate_id); setUploadSession(null); }}><span className="resume-mini-icon"><NavIcon name="file" /></span><span><strong>{item.filename || "Resume profile"}</strong><small>{item.name || "Name not detected"}</small></span><span className="resume-skill-count">{item.skills.length} skills</span></button>)}</div>{selected && <ResumeEditor key={selected.candidate_id} resume={selected} onSaved={(updated) => setResumes((previous) => previous.map((item) => item.candidate_id === updated.candidate_id ? updated : item))} />}</div>}
  </Page>;
}

function ResumeEditor({ resume, onSaved }) {
  const [form, setForm] = useState({ name: resume.name || "", email: resume.email || "", phone: resume.phone || "", skills: (resume.skills || []).join("\n"), experience_years: resume.experience_years ?? "", experience: (resume.experience || []).join("\n"), education: (resume.education || []).join("\n"), projects: (resume.projects || []).join("\n"), domain_tags: (resume.domain_tags || []).join("\n") });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [editedFields, setEditedFields] = useState(resume.edited_fields || []);
  function change(key, value) { setForm((previous) => ({ ...previous, [key]: value })); }
  async function save(event) {
    event.preventDefault(); setSaving(true); setError(""); setMessage("");
    try {
      const data = { ...form, experience_years: form.experience_years === "" ? null : Number(form.experience_years) };
      for (const key of ["skills", "experience", "education", "projects", "domain_tags"]) data[key] = form[key].split("\n").map((item) => item.trim()).filter(Boolean);
      const updated = await requestJson(`/resumes/${resume.candidate_id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
      setEditedFields(updated.edited_fields);
      onSaved(updated);
      setMessage(`Profile saved. ${updated.edited_fields.length} field${updated.edited_fields.length === 1 ? "" : "s"} differ from extracted values.`);
    } catch (error) { setError(error.message); }
    finally { setSaving(false); }
  }
  const fields = [["skills", "Skills", "One skill per line"], ["experience", "Work experience and internships", "One role or achievement per line"], ["education", "Education", "Degree, institution and year may be included"], ["projects", "Projects", "One project per line"], ["domain_tags", "Relevant domains", "One domain per line"]];
  return <section className="profile-editor"><div className="section-heading"><div><p className="eyebrow">PROFILE REVIEW</p><h2>{resume.name || "Resume profile"}</h2></div><a className="text-link" href={`/api/resumes/${resume.candidate_id}/file`} target="_blank" rel="noreferrer">View original <NavIcon name="arrow" /></a></div><div className="extraction-legend"><span className="legend-dot" /> Extracted from resume <span className="legend-edited">Edited</span> Values you change are marked as candidate-corrected and used for future interviews.</div><form className="profile-edit-form" onSubmit={save}>
    <div className="edit-grid"><label>Name {editedFields.includes("name") && <span className="field-edited">Corrected</span>}<input value={form.name} maxLength={255} onChange={(event) => change("name", event.target.value)} /></label><label>Email {editedFields.includes("email") && <span className="field-edited">Added / edited</span>}<input type="email" value={form.email} maxLength={320} onChange={(event) => change("email", event.target.value)} placeholder="Add contact email" /></label><label>Phone {editedFields.includes("phone") && <span className="field-edited">Added / edited</span>}<input value={form.phone} maxLength={40} onChange={(event) => change("phone", event.target.value)} placeholder="Add contact phone" /></label><label>Years of experience {editedFields.includes("experience_years") && <span className="field-edited">Corrected</span>}<input type="number" min="0" max="80" step="0.5" value={form.experience_years} onChange={(event) => change("experience_years", event.target.value)} /></label></div>
    <div className="edit-grid edit-grid-wide">{fields.map(([key, label, hint]) => <label key={key}>{label} {editedFields.includes(key) && <span className="field-edited">Corrected</span>}<textarea rows={key === "skills" ? 5 : 4} value={form[key]} onChange={(event) => change(key, event.target.value)} /><small>{hint}</small></label>)}</div>
    {error && <p className="error-banner" role="alert">{error}</p>}{message && <p className="success-banner" role="status">{message}</p>}<div className="editor-actions"><button className="primary-button" type="submit" disabled={saving}>{saving ? "Saving profile…" : "Save profile changes"}</button><Link className="secondary-button" to={`/prepare?candidate_id=${resume.candidate_id}`}>Use for interview</Link></div>
  </form></section>;
}

function PreparePage() {
  const [searchParams] = useSearchParams();
  const [resumes, setResumes] = useState(null);
  const [candidateId, setCandidateId] = useState(Number(searchParams.get("candidate_id")) || "");
  const [sessionId, setSessionId] = useState(Number(searchParams.get("session_id")) || null);
  const [jobRole, setJobRole] = useState("");
  const [jobDescription, setJobDescription] = useState("");
  const [count, setCount] = useState(5);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [generated, setGenerated] = useState(null);
  useEffect(() => { requestJson("/resumes").then((result) => setResumes(result.items)).catch((loadError) => setError(loadError.message)); }, []);
  async function generate(event) {
    event.preventDefault(); setError(""); setBusy(true);
    try {
      if (!candidateId) throw new Error("Choose a resume before preparing your interview.");
      let activeSessionId = sessionId;
      if (!activeSessionId) {
        const created = await requestJson(`/resumes/${candidateId}/sessions`, { method: "POST" });
        activeSessionId = created.session_id;
        setSessionId(activeSessionId);
      }
      const result = await requestJson("/interview/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ candidate_id: Number(candidateId), session_id: activeSessionId, count, job_role: jobRole.trim() || null, job_description: jobDescription.trim() || null }) });
      setGenerated(result);
    } catch (generateError) { setError(generateError.message); }
    finally { setBusy(false); }
  }
  const selected = resumes?.find((item) => item.candidate_id === Number(candidateId));
  return <Page eyebrow="INTERVIEW PREPARATION" title="Set up your practice" description="Choose a corrected resume profile and optionally add the role context you want to practice against.">
    {resumes === null ? <LoadingState label="Loading your profiles…" /> : resumes.length === 0 ? <EmptyState title="Add a resume first" text="Your resume profile gives the question generator candidate-specific evidence." action={<Link className="primary-button" to="/resumes">Go to My resumes</Link>} /> : <form className="prepare-form" onSubmit={generate}>
      <section className="form-section"><div className="form-section-heading"><span className="step-number">01</span><div><h2>Choose a resume</h2><p>Questions use the profile you reviewed in My resumes.</p></div></div><label className="field-label" htmlFor="resume-select">Resume profile<select id="resume-select" value={candidateId} onChange={(event) => { setCandidateId(Number(event.target.value)); setSessionId(null); setGenerated(null); }}><option value="">Select a resume</option>{resumes.map((item) => <option key={item.candidate_id} value={item.candidate_id}>{item.name || item.filename || `Resume ${item.candidate_id}`} · {item.skills.length} skills</option>)}</select></label>{selected && <div className="selected-profile"><span className="resume-mini-icon"><NavIcon name="file" /></span><div><strong>{selected.filename || "Resume profile"}</strong><span>{selected.skills.slice(0, 6).join(" · ")}{selected.skills.length > 6 ? ` · +${selected.skills.length - 6} more` : ""}</span></div><Link to="/resumes">Review profile</Link></div>}</section>
      <section className="form-section"><div className="form-section-heading"><span className="step-number">02</span><div><h2>Choose interview context</h2><p>Leave both role fields empty for a resume-only practice session.</p></div></div><label className="field-label" htmlFor="job-role">Target role <span className="optional-label">Optional</span><input id="job-role" value={jobRole} maxLength={100} onChange={(event) => setJobRole(event.target.value)} placeholder="e.g. Python Developer" /></label><label className="field-label" htmlFor="job-description">Job description <span className="optional-label">Optional</span><textarea id="job-description" value={jobDescription} maxLength={8000} rows={6} onChange={(event) => setJobDescription(event.target.value)} placeholder="Paste the role requirements. Only this session's provided context is used." /></label></section>
      <section className="form-section form-section-last"><div className="form-section-heading"><span className="step-number">03</span><div><h2>Set interview length</h2><p>Choose a focused practice length.</p></div></div><div className="length-options">{[5, 7, 10].map((length) => <button type="button" key={length} onClick={() => setCount(length)} className={`length-option ${count === length ? "length-selected" : ""}`} aria-pressed={count === length}><strong>{length}</strong><span>questions</span></button>)}</div></section>
      {error && <p className="error-banner" role="alert">{error}</p>}
      {generated ? <div className="generation-success"><span className="success-check">✓</span><div><strong>{generated.questions.length} grounded questions are ready.</strong><p>Review the evidence before you begin. You can always come back to your saved answers.</p></div><Link className="primary-button" to={`/interview/${generated.session_id}`}>Start interview <NavIcon name="arrow" /></Link></div> : <button className="primary-button prepare-submit" type="submit" disabled={busy || !candidateId}>{busy ? "Preparing grounded questions…" : `Generate ${count} interview questions`}</button>}
    </form>}
  </Page>;
}

function InterviewPage() {
  const { sessionId } = useParams();
  const navigate = useNavigate();
  const [interview, setInterview] = useState(null);
  const [answers, setAnswers] = useState({});
  const [skippedFollowups, setSkippedFollowups] = useState({});
  const [error, setError] = useState("");
  const [busyQuestion, setBusyQuestion] = useState(null);
  const [isCompleting, setIsCompleting] = useState(false);
  const [evaluationNotice, setEvaluationNotice] = useState("");
  const [currentIndex, setCurrentIndex] = useState(0);

  async function loadInterview(advanceToUnanswered = false) {
    try {
      const result = await requestJson(`/interview/${sessionId}`);
      setInterview(result);
      const primaryQuestions = result.questions.filter((question) => !question.is_followup);
      if (advanceToUnanswered) {
        const nextUnanswered = primaryQuestions.findIndex((question) => !question.answers?.length);
        setCurrentIndex(nextUnanswered >= 0 ? nextUnanswered : Math.max(0, primaryQuestions.length - 1));
      }
      setAnswers(Object.fromEntries(primaryQuestions.flatMap((question) => question.answers?.length
        ? [[question.id, question.answers.at(-1).answer || ""]] : []).concat(
        result.questions.filter((question) => question.is_followup).flatMap((question) => question.answers?.length
          ? [[question.id, question.answers.at(-1).answer || ""]] : []),
      )));
      setError("");
    } catch (loadError) { setError(loadError.message); }
  }

  useEffect(() => { loadInterview(true); }, [sessionId]);

  const hasPendingEvaluation = interview?.questions.some((question) =>
    question.answers?.at(-1)?.evaluation_status === "in_progress",
  ) || false;
  useEffect(() => {
    if (!hasPendingEvaluation) return undefined;
    const timer = window.setInterval(() => loadInterview(false), 2500);
    return () => window.clearInterval(timer);
  }, [sessionId, hasPendingEvaluation]);

  async function submitAnswer(questionId) {
    setBusyQuestion(questionId);
    setError("");
    try {
      const result = await requestJson(`/interview/${sessionId}/answers`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question_id: questionId, answer: answers[questionId] || "" }),
      });
      setEvaluationNotice(result.message || "");
      await loadInterview(true);
    } catch (submitError) { setError(submitError.message); }
    finally { setBusyQuestion(null); }
  }

  async function completeInterview() {
    if (isCompleting || busyQuestion !== null) return;
    const primaryQuestions = (interview?.questions || []).filter((question) => !question.is_followup);
    if (!primaryQuestions.length || primaryQuestions.some((question) => !question.answers?.length)) {
      setError("Save an answer for every primary question before completing the interview.");
      return;
    }
    const evaluationPending = (interview?.questions || []).some((question) =>
      question.answers?.at(-1)?.evaluation_status === "in_progress",
    );
    if (evaluationPending) {
      setError("Wait for pending answer submissions to finish before completing.");
      return;
    }
    setIsCompleting(true);
    setError("");
    try {
      await requestJson(`/interview/${sessionId}/complete`, { method: "POST" });
      const refreshed = await requestJson(`/interview/${sessionId}`);
      setInterview(refreshed);
      navigate(`/report/${sessionId}`);
    } catch (completionError) {
      setError(completionError.message);
      await loadInterview();
    } finally {
      setIsCompleting(false);
    }
  }

  return <Page title="Interview">
    <p>Session {sessionId}. Answers receive semantic feedback. Written clarity reflects only the written response; confidence and spoken communication are not assessed.</p>
    {error && <p className="error" role="alert">{error}</p>}
    {evaluationNotice && <p className="evaluation-notice" role="status">{evaluationNotice}</p>}
    {!interview && !error && <p>Loading interview…</p>}
    {interview && interview.questions.filter((item) => !item.is_followup).length === 0 && <p>No questions have been generated for this session yet.</p>}
    {interview?.questions.some((item) => !item.is_followup) && (() => {
      const primaryQuestions = interview.questions.filter((item) => !item.is_followup);
      const question = primaryQuestions[currentIndex];
      const total = primaryQuestions.length;
      const allAnswered = primaryQuestions.every((item) => item.answers?.length);
      const sessionCompleted = interview.status === "completed";
      const answerPending = hasPendingEvaluation;
      const renderAnswerForm = (item, label) => {
        if (sessionCompleted) return null;
        const saved = item.answers?.at(-1);
        const retryAllowed = saved?.evaluation_status === "unavailable" || saved?.evaluation_status === "legacy";
        const canSubmit = !saved || retryAllowed;
        return <>
          <label htmlFor={`answer-${item.id}`}>{label}</label>
          <textarea id={`answer-${item.id}`} maxLength={10000} rows={5} value={answers[item.id] || ""} onChange={(event) => setAnswers((previous) => ({ ...previous, [item.id]: event.target.value }))} />
          {saved?.evaluation_status === "in_progress" && <p role="status">Evaluation is in progress. Your answer is saved. You can continue to the next question.</p>}
          {canSubmit && <button type="button" disabled={busyQuestion === item.id || (!retryAllowed && !(answers[item.id] || "").trim())} onClick={() => submitAnswer(item.id)}>{busyQuestion === item.id ? "Saving and evaluating…" : saved?.evaluation_status === "legacy" ? "Evaluate semantically" : retryAllowed ? "Retry evaluation" : item.is_followup ? "Submit follow-up answer" : currentIndex === total - 1 ? "Submit final answer" : "Submit answer and continue"}</button>}
        </>;
      };
      return <section className="question-card" key={question.id}>
      <p className="eyebrow">Question {currentIndex + 1} of {total}</p>
      <progress className="interview-progress" value={currentIndex + 1} max={total} aria-label={`Question ${currentIndex + 1} of ${total}`} />
      <p className="eyebrow">{question.category || "Interview question"} · {question.difficulty}</p>
      <h2>{question.question}</h2>
      <p className="skill-tags">Skills: {(question.skill_tags || question.expected_concepts || []).join(", ")}</p>
      <GroundingFacts facts={question.supporting_facts} />
      {question.answers.map((item) => <EvaluationPanel key={item.id} answer={item} />)}
      {renderAnswerForm(question, "Your answer")}
      {(question.follow_ups || []).map((followup) => <article className="follow-up-card" key={followup.id}>
        <p className="eyebrow">Optional follow-up · not counted in the primary interview total</p>
        <h3>{followup.question}</h3>
        <GroundingFacts facts={followup.supporting_facts} />
        {followup.answers.map((item) => <EvaluationPanel key={item.id} answer={item} />)}
        {skippedFollowups[followup.id]
          ? <div className="follow-up-skip-status"><p role="status">Optional follow-up skipped.</p><button type="button" className="secondary-button" onClick={() => setSkippedFollowups((previous) => ({ ...previous, [followup.id]: false }))}>Answer follow-up instead</button></div>
          : <>{renderAnswerForm(followup, "Your follow-up answer")}{!followup.answers?.length && !sessionCompleted && <button type="button" className="secondary-button" onClick={() => setSkippedFollowups((previous) => ({ ...previous, [followup.id]: true }))}>Skip optional follow-up</button>}</>}
      </article>)}
      <div className="question-navigation">
        <button type="button" className="secondary-button" disabled={currentIndex === 0} onClick={() => setCurrentIndex((index) => previousQuestionIndex(index, total))}>Previous question</button>
        {question.answers?.length > 0 && currentIndex < total - 1 && <button type="button" onClick={() => setCurrentIndex((index) => nextQuestionIndex(index, total))}>Next question</button>}
      </div>
      {allAnswered && !sessionCompleted && <section className="completion-panel">
        <p className="next-step" role="status">All primary interview answers are saved. Optional follow-ups may be answered or skipped.</p>
        {answerPending && <p role="status">Waiting for a pending answer evaluation to finish before completion.</p>}
        <button type="button" className="complete-interview-button" disabled={isCompleting || busyQuestion !== null || answerPending} onClick={completeInterview}>{isCompleting ? "Completing interview…" : "Complete Interview & View Report"}</button>
      </section>}
      {sessionCompleted && <Link className="complete-interview-button button-link" to={`/report/${sessionId}`}>View final report</Link>}
    </section>;
    })()}
  </Page>;
}

function ReportPage() {
  const { sessionId } = useParams();
  const [report, setReport] = useState(null);
  const [sessionContext, setSessionContext] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    requestJson(`/interview/${sessionId}/report`)
      .then((result) => { if (active) setReport(result); })
      .catch((loadError) => { if (active) setError(loadError.message); });
    requestJson(`/interview/${sessionId}`)
      .then((result) => { if (active) setSessionContext(result); })
      .catch(() => {});
    return () => { active = false; };
  }, [sessionId]);

  return <Page title="Interview performance report">
    {error && <p className="error" role="alert">{error}</p>}
    {!report && !error && <p>Loading interview report…</p>}
    {sessionContext && <section className="report-summary">
      <p className="eyebrow">Resume profile linked to session {sessionContext.session_id} · candidate record {sessionContext.candidate_id}</p>
      {sessionContext.job_role && <p>Target role: {sessionContext.job_role}</p>}
      {sessionContext.profile?.skills?.length > 0 && <p>Skills: {sessionContext.profile.skills.join(", ")}</p>}
      {sessionContext.profile?.projects?.length > 0 && <><strong>Projects on the linked profile</strong><ul>{sessionContext.profile.projects.map((fact, index) => <li key={`project-${index}`}>{fact}</li>)}</ul></>}
      {!sessionContext.profile && <p>Profile details are not available for this session.</p>}
    </section>}
    {report && <>
      <section className="report-summary">
        <p className="eyebrow">Session {sessionId} · completed</p>
        {typeof report.overall_score === "number"
          ? <h2>Overall semantic score: {report.overall_score}/10</h2>
          : <h2>Overall score unavailable</h2>}
        {report.summary.overall_score === null && <p>No semantic evaluations were available, so an overall score was not calculated.</p>}
        <p>{report.summary.primary_answered_count} of {report.summary.primary_question_count} primary questions answered · {report.summary.semantic_evaluation_count} semantic evaluations available</p>
        {report.summary.evaluation_unavailable_count > 0 && <p>{report.summary.evaluation_unavailable_count} primary answers have no semantic score. Saved answers are preserved.</p>}
        {report.summary.dimension_scores && <div className="score-grid">{Object.entries(report.summary.dimension_scores).map(([dimension, score]) => <div key={dimension}><span>{dimension.replaceAll("_", " ")}</span><strong>{score}/10</strong></div>)}</div>}
      </section>
      <h2>Question feedback</h2>
      {report.summary.question_results.map((item) => <article className="report-question" key={item.question_id}>
        <p className="eyebrow">{item.category || "Interview question"} · {item.difficulty} · {item.evaluation_status}</p>
        <GroundingFacts facts={item.supporting_facts} />
        {item.evaluation
          ? <EvaluationPanel answer={{ evaluation: item.evaluation, evaluation_status: item.evaluation_status }} />
          : <p>No semantic score is available for this answer.</p>}
      </article>)}
      {report.summary.follow_up_results?.length > 0 && <>
        <h2>Optional follow-up feedback</h2>
        {report.summary.follow_up_results.map((item) => <article className="report-question" key={item.question_id}>
          <p className="eyebrow">Follow-up for question {item.parent_question_id} · {item.evaluation_status}</p>
          {item.evaluation
            ? <EvaluationPanel answer={{ evaluation: item.evaluation, evaluation_status: item.evaluation_status }} />
            : <p>{item.answer_id ? "An answer was saved, but semantic evaluation is not available." : "No answer was submitted for this optional follow-up."}</p>}
        </article>)}
      </>}
      <Link className="button-link" to={`/interview/${sessionId}`}>Review interview answers</Link>
    </>}
  </Page>;
}

function HistoryPage() {
  const [status, setStatus] = useState("all");
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const pageSize = 10;
  useEffect(() => {
    setData(null); setError("");
    requestJson(`/interviews?status=${status}&sort=${sort}&page=${page}&page_size=${pageSize}`)
      .then(setData).catch((loadError) => setError(loadError.message));
  }, [status, sort, page]);
  return <Page eyebrow="YOUR INTERVIEWS" title="Interview history" description="Resume a practice session or revisit a completed report.">
    <div className="history-controls"><label>Status<select value={status} onChange={(event) => { setStatus(event.target.value); setPage(1); }}><option value="all">All interviews</option><option value="active">In progress</option><option value="completed">Completed</option></select></label><label>Sort<select value={sort} onChange={(event) => { setSort(event.target.value); setPage(1); }}><option value="newest">Newest first</option><option value="oldest">Oldest first</option></select></label></div>
    {error && <p className="error-banner" role="alert">{error}</p>}{!data && !error ? <LoadingState label="Loading your interview history…" /> : data?.items.length ? <><InterviewList items={data.items} /><div className="pagination"><span>Showing {((page - 1) * pageSize) + 1}–{Math.min(page * pageSize, data.total)} of {data.total}</span><div><button className="secondary-button" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>Previous</button><button className="secondary-button" disabled={page * pageSize >= data.total} onClick={() => setPage((value) => value + 1)}>Next</button></div></div></> : data && <EmptyState title="No interviews match this view" text="Try another filter or prepare a new practice interview." action={<Link className="primary-button" to="/prepare">Prepare interview</Link>} />}
  </Page>;
}

function PerformancePage() {
  const [performance, setPerformance] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const history = await requestJson("/interviews?status=completed&page=1&page_size=50&sort=newest");
        const reports = await Promise.all(history.items.filter((item) => item.report_available).map((item) => requestJson(`/interview/${item.session_id}/report`)));
        const dimensions = ["technical_correctness", "conceptual_understanding", "relevance", "completeness", "practical_application", "communication_clarity"];
        const averages = Object.fromEntries(dimensions.map((key) => {
          const values = reports.map((report) => report.summary.dimension_scores?.[key]).filter((value) => typeof value === "number");
          return [key, values.length ? Math.round(values.reduce((sum, value) => sum + value, 0) / values.length * 10) / 10 : null];
        }));
        if (active) setPerformance({ reports: reports.length, dimensions: averages });
      } catch (loadError) { if (active) setError(loadError.message); }
    }
    load(); return () => { active = false; };
  }, []);
  return <Page eyebrow="PERFORMANCE" title="Performance overview" description="A summary of saved semantic evaluation dimensions across your completed reports.">
    {error && <p className="error-banner" role="alert">{error}</p>}{!performance && !error ? <LoadingState label="Calculating from your saved reports…" /> : performance?.reports ? <><div className="insight-note"><strong>{performance.reports} completed report{performance.reports === 1 ? "" : "s"} included</strong><span>These averages describe AI-generated coaching feedback, not an objective measure of ability.</span></div><div className="dimension-grid">{Object.entries(performance.dimensions).map(([name, score]) => <article className="dimension-card" key={name}><span>{name.replaceAll("_", " ")}</span><strong>{score == null ? "—" : `${score}/10`}</strong><div className="dimension-track"><span style={{ width: `${score == null ? 0 : score * 10}%` }} /></div></article>)}</div><EmptyState icon="chart" title="Skill-level trends are not available yet" text="Reports currently score six answer dimensions. Skill-by-skill longitudinal analytics will appear after that assessment model is implemented." /></> : <EmptyState icon="chart" title="Complete an interview to see performance" text="Your scores will appear here only after a completed interview has saved semantic evaluations." action={<Link className="primary-button" to="/prepare">Prepare an interview</Link>} />}
  </Page>;
}

function RoadmapPage() {
  return <Page eyebrow="LEARNING" title="Learning roadmap" description="A future place for a practical plan based on your interview feedback."><EmptyState icon="book" title="Learning roadmaps are coming later" text="This milestone does not generate a learning plan or suggest external courses. Your saved reports remain available in Interview history." action={<Link className="secondary-button" to="/history">Review interview reports</Link>} /></Page>;
}

function SettingsPage() {
  const { user, saveAccount } = useAuth();
  const [fullName, setFullName] = useState(user.full_name);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  async function submit(event) {
    event.preventDefault(); setSaving(true); setError(""); setMessage("");
    try { await saveAccount(fullName.trim()); setMessage("Account profile updated."); }
    catch (saveError) { setError(saveError.message); }
    finally { setSaving(false); }
  }
  return <Page eyebrow="ACCOUNT" title="Settings" description="Manage the basic profile details associated with your account."><section className="settings-card"><form className="profile-edit-form" onSubmit={submit}><label className="field-label">Full name<input value={fullName} maxLength={120} onChange={(event) => setFullName(event.target.value)} required /></label><label className="field-label">Email address<input value={user.email} readOnly /><small>Email is used as your sign-in identifier and cannot be changed here.</small></label>{error && <p className="error-banner" role="alert">{error}</p>}{message && <p className="success-banner" role="status">{message}</p>}<button className="primary-button" type="submit" disabled={saving}>{saving ? "Saving…" : "Save account details"}</button></form><div className="security-callout"><strong>Account security</strong><p>Your login uses a server-managed session cookie. A password change and active-session management page are not included in this milestone.</p></div></section></Page>;
}

function GroundingFacts({ facts }) {
  if (!facts?.length) return <small className="grounding-note">No stored source citation (legacy question).</small>;
  return <details className="grounding-facts">
    <summary>Question grounding · {facts.map((fact) => `${fact.source}: ${fact.section}`).join("; ")}</summary>
    <ul>{facts.map((fact, index) => <li key={`${fact.source}-${fact.section}-${index}`}><strong>{fact.section}:</strong> {fact.fact}</li>)}</ul>
  </details>;
}

function EvaluationPanel({ answer }) {
  const evaluation = answer.evaluation;
  if (!evaluation) {
    if (answer.legacy_evaluation) {
      const coverage = answer.legacy_evaluation.evidence_coverage;
      return <div className="evaluation legacy-evaluation">
        <strong>Historical phrase coverage only{typeof coverage === "number" ? `: ${Math.round(coverage * 100)}%` : ""}</strong>
        <p>This is not a semantic score. Submit the saved answer again to request Gemini evaluation.</p>
      </div>;
    }
    return <div className="evaluation" role="status">
      {answer.evaluation_status === "in_progress" ? "Semantic evaluation is in progress." : "This answer is saved; semantic evaluation is not available yet."}
    </div>;
  }
  if (evaluation.evidence_coverage !== undefined) {
    return <div className="evaluation legacy-evaluation">This historical answer has literal evidence coverage only; no semantic score is available.</div>;
  }
  const dimensions = [
    ["Technical correctness", evaluation.technical_correctness],
    ["Conceptual understanding", evaluation.conceptual_understanding],
    ["Relevance", evaluation.relevance],
    ["Completeness", evaluation.completeness],
    ["Practical application", evaluation.practical_application],
    ["Written clarity", evaluation.communication_clarity],
  ];
  return <section className="evaluation" aria-label="Semantic answer evaluation">
    <div className="evaluation-score"><strong>Overall score: {evaluation.overall_score}/10</strong><span>{evaluation.summary}</span></div>
    <div className="score-grid">{dimensions.map(([label, score]) => <div key={label}><span>{label}</span><strong>{score}/10</strong></div>)}</div>
    {evaluation.strengths?.length > 0 && <div><strong>Strengths</strong><ul>{evaluation.strengths.map((item) => <li key={item}>{item}</li>)}</ul></div>}
    {evaluation.missing_concepts?.length > 0 && <div><strong>Areas to cover</strong><ul>{evaluation.missing_concepts.map((item) => <li key={item}>{item}</li>)}</ul></div>}
    {evaluation.technical_inaccuracies?.length > 0 && <div><strong>Technical inaccuracies</strong><ul>{evaluation.technical_inaccuracies.map((item) => <li key={item}>{item}</li>)}</ul></div>}
    {evaluation.improvement_suggestions?.length > 0 && <div><strong>Actionable suggestions</strong><ul>{evaluation.improvement_suggestions.map((item) => <li key={item}>{item}</li>)}</ul></div>}
    {evaluation.stronger_answer_example && <div><strong>Example of a stronger answer</strong><p>{evaluation.stronger_answer_example}</p></div>}
    {evaluation.follow_up_recommended && <p className="follow-up-label">An optional follow-up question is available below.</p>}
    <small>Scores are AI-generated guidance. Written clarity is not spoken communication skill; confidence is not measured.</small>
  </section>;
}

export function App() {
  return <AuthProvider><BrowserRouter><Routes>
    <Route path="/login" element={<AuthPage mode="login" />} />
    <Route path="/register" element={<AuthPage mode="register" />} />
    <Route path="/" element={<ProtectedLayout />}>
      <Route index element={<DashboardPage />} />
      <Route path="upload" element={<Navigate to="/resumes" replace />} />
      <Route path="resumes" element={<ResumesPage />} />
      <Route path="prepare" element={<PreparePage />} />
      <Route path="history" element={<HistoryPage />} />
      <Route path="performance" element={<PerformancePage />} />
      <Route path="roadmap" element={<RoadmapPage />} />
      <Route path="settings" element={<SettingsPage />} />
      <Route path="interview/:sessionId" element={<InterviewPage />} />
      <Route path="report/:sessionId" element={<ReportPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Route>
  </Routes></BrowserRouter></AuthProvider>;
}

const root = typeof document !== "undefined" ? document.getElementById("root") : null;
if (root) createRoot(root).render(<StrictMode><App /></StrictMode>);
