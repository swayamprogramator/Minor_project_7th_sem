export function protectedRouteState(authStatus, user, from = "/") {
  if (authStatus === "loading") return { kind: "loading" };
  if (!user) return { kind: "redirect", to: "/login", from };
  return { kind: "allow" };
}

export function validateAuthForm({ fullName = "", email = "", password = "", confirmation = "", mode = "login" }) {
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) return "Enter a valid email address.";
  if (mode === "register" && !fullName.trim()) return "Enter your name.";
  if (mode === "register" && password.length < 12) return "Use a password with at least 12 characters.";
  if (password.length > 128) return "Password must be 128 characters or fewer.";
  if (mode === "register" && password !== confirmation) return "Passwords do not match.";
  if (!password) return "Enter your password.";
  return "";
}
