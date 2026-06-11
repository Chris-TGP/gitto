import { LoginClient } from "./LoginClient";

export const dynamic = "force-dynamic";

export default function LoginPage() {
  const inviteOnly = (process.env.GITTO_SIGNUP_MODE ?? "invite") !== "open";
  return <LoginClient inviteOnly={inviteOnly} />;
}
