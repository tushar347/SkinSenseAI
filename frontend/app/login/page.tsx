import { LoginForm } from "../../components/LoginForm";

export default function LoginPage() {
  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <LoginForm
        heading="Welcome back"
        lede="Sign in to view your private profile, scans, and routine."
      >
        <p>
          <a href="/register">Create an account</a>
        </p>
        <p>
          Looking for a workspace?{" "}
          <a href="/seller/login">Seller sign-in</a> ·{" "}
          <a href="/admin/login">Admin sign-in</a>
        </p>
      </LoginForm>
    </main>
  );
}
