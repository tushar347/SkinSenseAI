import { LoginForm } from "../../../components/LoginForm";

export default function SellerLoginPage() {
  return (
    <main className="check shell">
      <a href="/">Back to SkinSense</a>
      <LoginForm
        heading="Seller sign-in"
        lede="Sign in to manage your shop, listings and orders."
      >
        <p>
          Not a seller yet? <a href="/login">Sign in as a customer</a> and apply
          from your dashboard.
        </p>
      </LoginForm>
    </main>
  );
}
