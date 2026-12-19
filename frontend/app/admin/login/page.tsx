import { LoginForm } from "../../../components/LoginForm";

export default function AdminLoginPage() {
  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <LoginForm
        heading="Admin sign-in"
        lede="Sign in to the operations workspace."
      >
        <p>
          This page is a shortcut, not a gate. Every admin route checks the role
          on the server, so an account without it is refused by the API whatever
          page it signed in from.
        </p>
        <p>
          <a href="/login">Customer sign-in</a>
        </p>
      </LoginForm>
    </main>
  );
}
