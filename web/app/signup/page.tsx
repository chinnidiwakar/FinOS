import { SignupForm } from "./signup-form";

export default function SignupPage() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <div className="w-full max-w-sm space-y-6">
        <div className="text-center">
          <h1 className="font-display text-3xl font-semibold tracking-tight">Fin<span className="text-primary">OS</span></h1>
          <p className="text-muted-foreground text-sm mt-1">Create your account</p>
        </div>
        <SignupForm />
      </div>
    </div>
  );
}
