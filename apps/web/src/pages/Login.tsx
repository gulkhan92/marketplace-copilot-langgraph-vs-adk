import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { z } from "zod";
import { Logo } from "@/components/layout/Logo";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/form";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Seo } from "@/lib/seo";

const schema = z.object({
  email: z.email("Enter your email address."),
  password: z.string().min(1, "Enter your password."),
});
type Values = z.infer<typeof schema>;

export default function Login() {
  const { login, user, restore } = useAuth();
  useEffect(() => restore(), [restore]);
  const navigate = useNavigate();
  const [search] = useSearchParams();
  // Only an address inside the application is followed after sign-in (no open redirect).
  const requested = search.get("next") ?? "";
  const next = /^\/app(\/|\?|$)/.test(requested) && !requested.startsWith("//") ? requested : "/app";
  const [problem, setProblem] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(schema) });

  if (user) return <Navigate to={next} replace />;

  const onSubmit = handleSubmit(async ({ email, password }) => {
    setProblem(null);
    try {
      await login(email, password);
      navigate(next);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) setProblem("The email or password is not correct.");
      else if (error instanceof ApiError && error.status === 429)
        setProblem("Too many attempts. Wait a moment before trying again.");
      else if (error instanceof ApiError) setProblem(error.message);
      else setProblem("Something went wrong. Please try again.");
    }
  });

  return (
    <>
      <Seo title="Log in" path="/login" noindex />
      <div className="container-page grid min-h-[70vh] place-items-center py-12">
        <div className="w-full max-w-md rounded-xl border border-border bg-card p-8 shadow-elev-2">
          <div className="mb-6 flex justify-center">
            <Logo />
          </div>
          <h1 className="text-h2 text-center">Log in</h1>
          <p className="mt-2 text-center text-muted-foreground">Use the account an administrator created for you.</p>
          <form onSubmit={onSubmit} noValidate className="mt-8 grid gap-5">
            {problem ? (
              <p role="alert" className="rounded-md border border-danger/40 bg-danger-soft p-3 font-semibold text-danger">
                {problem}
              </p>
            ) : null}
            <Field label="Email" error={errors.email?.message}>
              {(a) => <Input {...a} type="email" autoComplete="username" {...register("email")} />}
            </Field>
            <Field label="Password" error={errors.password?.message}>
              {(a) => <Input {...a} type="password" autoComplete="current-password" {...register("password")} />}
            </Field>
            <Button type="submit" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Signing in..." : "Log in"}
            </Button>
          </form>
          <p className="mt-6 text-center text-sm text-muted-foreground">
            No account? <Link to="/contact" className="font-semibold text-accent underline">Request a demo</Link>.
          </p>
        </div>
      </div>
    </>
  );
}
