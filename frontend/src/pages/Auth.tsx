import { zodResolver } from "@hookform/resolvers/zod";
import { Eye, EyeOff } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { GuestOnly } from "@/components/AppShell";
import { Ambient } from "@/components/fx/Ambient";
import { Logo } from "@/components/Logo";
import { Chip, EmbossedMark, MetalCard } from "@/components/MetalCard";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { HANDLE_RE } from "@/lib/paylink";
import { safeNext } from "@/lib/utils";

/** The card on the left fills in with the name and handle as they're typed. */
function AuthLayout({ title, subtitle, children, footer, name, handle }: { title: string; subtitle: ReactNode; children: ReactNode; footer: ReactNode; name?: string; handle?: string }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.1fr_1fr]">
      <Ambient strong />
      <aside className="relative hidden flex-col justify-center overflow-hidden border-r border-line px-[8%] lg:flex" aria-hidden>
        <div className="grid-lines absolute inset-0" />
        <MetalCard
          float
          className="relative mx-auto max-w-[460px]"
          front={
            <>
              <div className="flex items-start justify-between">
                <EmbossedMark />
                <Chip />
              </div>
              <div className="mt-auto">
                <p className="display min-h-[1.2em] truncate text-3xl font-semibold">{name || "PayStream"}</p>
                <p className="mt-1 text-[15px] text-[#c9c4bf]">{handle ? `@${handle}` : "Simulated wallet"}</p>
              </div>
            </>
          }
        />
        <p className="display relative mx-auto mt-14 max-w-[460px] text-[clamp(1.8rem,2.6vw,2.6rem)] leading-[1.1] font-semibold text-balance">Every payment checked. Every cent accounted for.</p>
      </aside>
      <div className="flex flex-col items-center px-5 py-10 lg:justify-center">
      <Link to="/" aria-label="PayStream AI home" className="mb-10">
        <Logo />
      </Link>
      <main className="w-full max-w-[400px]">
        <h1 className="text-[2.4rem] leading-tight font-semibold tracking-[-0.03em]">{title}</h1>
        <p className="mt-1.5 text-muted">{subtitle}</p>
        <div className="mt-8">{children}</div>
        <p className="mt-6 text-center text-sm text-muted">{footer}</p>
      </main>
      <p className="pt-10 text-[13px] text-muted max-lg:mt-auto">Simulated payments. No real money moves.</p>
      </div>
    </div>
  );
}

function PasswordInput(props: React.ComponentProps<typeof Input>) {
  const [shown, setShown] = useState(false);
  return (
    <div className="relative">
      <Input {...props} type={shown ? "text" : "password"} className="pr-11" />
      <Button
        type="button"
        variant="quiet"
        size="icon-sm"
        className="absolute top-1 right-1"
        onClick={() => setShown((s) => !s)}
        aria-label={shown ? "Hide password" : "Show password"}
        aria-pressed={shown}
      >
        {shown ? <EyeOff /> : <Eye />}
      </Button>
    </div>
  );
}

function FormError({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-[10px] bg-risk-soft px-3 py-2.5 text-sm text-risk">
      {message}
    </p>
  );
}

const loginSchema = z.object({
  email: z.email("Enter a valid email address."),
  password: z.string().min(1, "Enter your password."),
});

export function Login() {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  return (
    <GuestOnly to={next}>
      <LoginForm next={next} />
    </GuestOnly>
  );
}

function LoginForm({ next }: { next: string }) {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const form = useForm({ resolver: zodResolver(loginSchema), defaultValues: { email: "", password: "" } });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ email, password }) => {
    setError(null);
    try {
      await login(email, password);
      navigate(next, { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't sign in. Try again.");
    }
  });

  return (
    <AuthLayout
      title="Sign in"
      subtitle="Welcome back to PayStream."
      footer={
        <>
          New to PayStream?{" "}
          <Link to={`/register${next !== "/dashboard" ? `?next=${encodeURIComponent(next)}` : ""}`} className="font-medium text-flow hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} className="grid gap-4" noValidate>
        <FormError message={error} />
        <Field label="Email" error={errors.email?.message}>
          {(a) => <Input {...a} type="email" autoComplete="email" autoFocus {...form.register("email")} />}
        </Field>
        <Field label="Password" error={errors.password?.message}>
          {(a) => <PasswordInput {...a} autoComplete="current-password" {...form.register("password")} />}
        </Field>
        <Button type="submit" size="lg" loading={isSubmitting} className="mt-2">
          Sign in
        </Button>
      </form>
    </AuthLayout>
  );
}

const registerSchema = z.object({
  full_name: z.string().trim().min(1, "Enter your name.").max(100, "Use at most 100 characters."),
  email: z.email("Enter a valid email address."),
  handle: z
    .string()
    .trim()
    .transform((v) => v.toLowerCase().replace(/^@/, ""))
    .refine((v) => v === "" || HANDLE_RE.test(v), "Use 3–32 lowercase letters, numbers, dots, dashes or underscores."),
  password: z.string().min(10, "Use at least 10 characters.").max(128, "Use at most 128 characters."),
});

export function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const form = useForm({
    resolver: zodResolver(registerSchema),
    defaultValues: { full_name: "", email: "", handle: "", password: "" },
  });
  const typed = useWatch({ control: form.control });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ handle, ...rest }) => {
    setError(null);
    try {
      const user = await register({ ...rest, ...(handle ? { handle } : {}) });
      toast.success(`Welcome, ${user.full_name.split(" ")[0]}. Your handle is @${user.handle}.`);
      navigate(safeNext(params.get("next")), { replace: true });
    } catch (err) {
      let shownOnField = false;
      if (err instanceof ApiError) {
        for (const [field, message] of Object.entries(err.fields)) {
          if (field in registerSchema.shape) {
            form.setError(field as keyof typeof registerSchema.shape, { message });
            shownOnField = true;
          }
        }
      }
      // An error already shown under its field doesn't need repeating above the form.
      if (!shownOnField) setError(err instanceof ApiError ? err.message : "Couldn't create your account. Try again.");
    }
  });

  return (
    <AuthLayout
      title="Create your account"
      name={typed.full_name?.trim()}
      handle={typed.handle?.trim().replace(/^@/, "").toLowerCase()}
      subtitle="Get a wallet, a handle and a QR code in under a minute."
      footer={
        <>
          Already have an account?{" "}
          <Link to="/login" className="font-medium text-flow hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} className="grid gap-4" noValidate>
        <FormError message={error} />
        <Field label="Full name" error={errors.full_name?.message}>
          {(a) => <Input {...a} autoComplete="name" autoFocus {...form.register("full_name")} />}
        </Field>
        <Field label="Email" error={errors.email?.message}>
          {(a) => <Input {...a} type="email" autoComplete="email" {...form.register("email")} />}
        </Field>
        <Field label="Handle (optional)" hint="How people find you, like @alice. Leave blank and we'll make one from your email." error={errors.handle?.message}>
          {(a) => (
            <div className="relative">
              <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted">@</span>
              <Input {...a} className="pl-7" autoComplete="username" autoCapitalize="none" spellCheck={false} {...form.register("handle")} />
            </div>
          )}
        </Field>
        <Field label="Password" hint="At least 10 characters." error={errors.password?.message}>
          {(a) => <PasswordInput {...a} autoComplete="new-password" {...form.register("password")} />}
        </Field>
        <Button type="submit" size="lg" loading={isSubmitting} className="mt-2">
          Create account
        </Button>
      </form>
    </AuthLayout>
  );
}
