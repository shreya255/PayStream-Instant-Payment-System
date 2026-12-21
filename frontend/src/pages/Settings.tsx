import { useMutation } from "@tanstack/react-query";
import { LogOut, Monitor, Moon, Sun } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { useLocation } from "react-router";
import { toast } from "sonner";
import { useSignOut } from "@/components/AppShell";
import { PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { Panel, Switch } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useAuth, useMe } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import type { Me, Theme, TokenOut } from "@/lib/types";
import { cn } from "@/lib/utils";

const SECTIONS = [
  ["profile", "Profile"],
  ["password", "Password"],
  ["pin", "Transaction PIN"],
  ["appearance", "Appearance"],
  ["notifications", "Notifications"],
  ["sign-out", "Sign out"],
] as const;

function Section({ id, title, description, children }: { id: string; title: string; description?: string; children: ReactNode }) {
  return (
    <Panel id={id} className="scroll-mt-24 p-6" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="text-lg font-semibold">
        {title}
      </h2>
      {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
      <div className="mt-5">{children}</div>
    </Panel>
  );
}

function useProfileUpdate() {
  const { updateUser } = useAuth();
  return useMutation({
    mutationFn: (body: Partial<Pick<Me, "full_name" | "theme" | "notify_payments" | "notify_security" | "notify_product">>) =>
      api<Me>("/api/v1/me", { method: "PATCH", body }),
    onSuccess: updateUser,
  });
}

function ProfileSection() {
  const me = useMe();
  const [name, setName] = useState(me.full_name);
  const update = useProfileUpdate();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    update.mutate({ full_name: name.trim() }, { onSuccess: () => toast.success("Profile saved") });
  };
  return (
    <Section id="profile" title="Profile" description="Your name is what people see when you pay them or they pay you.">
      <form onSubmit={submit} className="grid max-w-md gap-4">
        <Field label="Full name" error={update.error?.message ?? (name.trim() ? undefined : "Enter your name.")}>
          {(a) => <Input {...a} autoComplete="name" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <dl className="grid grid-cols-[7rem_1fr] gap-y-2 text-[15px]">
          <dt className="text-muted">Email</dt>
          <dd className="truncate">{me.email}</dd>
          <dt className="text-muted">Handle</dt>
          <dd>@{me.handle}</dd>
          <dt className="text-muted">Member since</dt>
          <dd>{new Date(me.created_at).toLocaleDateString(undefined, { month: "long", year: "numeric" })}</dd>
        </dl>
        <Button type="submit" className="justify-self-start" loading={update.isPending} disabled={!name.trim() || name.trim() === me.full_name}>
          Save profile
        </Button>
      </form>
    </Section>
  );
}

function PasswordSection() {
  const me = useMe();
  const { acceptSession } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const change = useMutation({
    mutationFn: () =>
      api<TokenOut>("/api/v1/me/password", { method: "POST", body: { current_password: current, new_password: next } }),
    onSuccess: (session) => {
      acceptSession(session);
      setCurrent("");
      setNext("");
      toast.success("Password changed. Any other devices were signed out.");
    },
  });
  const tooShort = next.length > 0 && next.length < 10;
  return (
    <Section id="password" title="Password" description="Changing it signs you out everywhere else.">
      <form
        className="grid max-w-md gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (current && next.length >= 10) change.mutate();
        }}
      >
        {/* Helps password managers match the account. */}
        <input type="text" autoComplete="username" value={me.email} readOnly hidden />
        <Field label="Current password" error={change.error?.message}>
          {(a) => <Input {...a} type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />}
        </Field>
        <Field label="New password" hint="At least 10 characters." error={tooShort ? "Use at least 10 characters." : undefined}>
          {(a) => <Input {...a} type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />}
        </Field>
        <Button type="submit" className="justify-self-start" loading={change.isPending} disabled={!current || next.length < 10}>
          Change password
        </Button>
      </form>
    </Section>
  );
}

function PinSection() {
  const me = useMe();
  const { updateUser } = useAuth();
  const [pin, setPin] = useState("");
  const [repeat, setRepeat] = useState("");
  const [password, setPassword] = useState("");
  const set = useMutation({
    mutationFn: () => api("/api/v1/me/pin", { method: "PUT", body: { pin, password } }),
    onSuccess: () => {
      toast.success(me.has_pin ? "PIN changed" : "PIN set. You can send money now.");
      updateUser({ ...me, has_pin: true });
      setPin("");
      setRepeat("");
      setPassword("");
    },
  });
  const valid = /^\d{4,6}$/.test(pin);
  const mismatch = repeat.length > 0 && repeat !== pin;
  const digits = (v: string) => v.replace(/\D/g, "").slice(0, 6);
  return (
    <Section
      id="pin"
      title="Transaction PIN"
      description={me.has_pin ? "You confirm every payment with this PIN. Five wrong tries pause payments for 15 minutes." : "Set a 4 to 6 digit PIN. You'll confirm every payment with it."}
    >
      <form
        className="grid max-w-md gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid && repeat === pin && password) set.mutate();
        }}
      >
        <input type="text" autoComplete="username" value={me.email} readOnly hidden />
        <div className="grid grid-cols-2 gap-3">
          <Field label={me.has_pin ? "New PIN" : "PIN"} error={pin && !valid ? "Use 4 to 6 digits." : undefined}>
            {(a) => <Input {...a} type="password" inputMode="numeric" autoComplete="off" value={pin} onChange={(e) => setPin(digits(e.target.value))} />}
          </Field>
          <Field label="Repeat PIN" error={mismatch ? "The PINs don't match." : undefined}>
            {(a) => <Input {...a} type="password" inputMode="numeric" autoComplete="off" value={repeat} onChange={(e) => setRepeat(digits(e.target.value))} />}
          </Field>
        </div>
        <Field label="Your password" hint="To confirm it's you." error={set.error?.message}>
          {(a) => <Input {...a} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <Button type="submit" className="justify-self-start" loading={set.isPending} disabled={!valid || repeat !== pin || !password}>
          {me.has_pin ? "Change PIN" : "Set PIN"}
        </Button>
      </form>
    </Section>
  );
}

const THEMES: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: "system", label: "Match device", icon: Monitor },
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
];

function AppearanceSection() {
  const { theme, setTheme } = useTheme();
  const update = useProfileUpdate();
  const choose = (value: Theme) => {
    setTheme(value);
    update.mutate({ theme: value }); // remembered for your other devices
  };
  return (
    <Section id="appearance" title="Appearance">
      <div role="radiogroup" aria-label="Theme" className="grid max-w-md grid-cols-3 gap-2">
        {THEMES.map(({ value, label, icon: Icon }) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={theme === value}
            onClick={() => choose(value)}
            className={cn(
              "flex flex-col items-center gap-2 rounded-xl border px-3 py-4 text-sm transition-colors",
              theme === value ? "border-flow bg-flow-soft font-medium" : "border-line-strong hover:bg-surface-2",
            )}
          >
            <Icon className="size-5" aria-hidden />
            {label}
          </button>
        ))}
      </div>
    </Section>
  );
}

const NOTIFY = [
  ["notify_payments", "Payments", "Money you send and receive."],
  ["notify_security", "Security", "Sign-ins, password and PIN changes."],
  ["notify_product", "Product news", "New PayStream features, now and then."],
] as const;

function NotificationsSection() {
  const me = useMe();
  const update = useProfileUpdate();
  return (
    <Section id="notifications" title="Notifications" description="PayStream doesn't send emails yet. Your choices are saved and will apply once it does.">
      <ul className="grid max-w-md gap-4">
        {NOTIFY.map(([key, label, hint]) => (
          <li key={key} className="flex items-center justify-between gap-4">
            <span>
              <span id={`${key}-label`} className="block font-medium">
                {label}
              </span>
              <span className="block text-sm text-muted">{hint}</span>
            </span>
            <Switch
              aria-labelledby={`${key}-label`}
              checked={me[key]}
              disabled={update.isPending}
              onCheckedChange={(checked) =>
                update.mutate({ [key]: checked }, { onError: (err) => toast.error(err.message) })
              }
            />
          </li>
        ))}
      </ul>
    </Section>
  );
}

export default function Settings() {
  const signOut = useSignOut();
  const { hash } = useLocation();

  useEffect(() => {
    if (!hash) return;
    const target = document.getElementById(hash.slice(1));
    target?.scrollIntoView({ behavior: "smooth", block: "start" });
    target?.querySelector<HTMLInputElement>("input:not([hidden])")?.focus({ preventScroll: true });
  }, [hash]);

  return (
    <div>
      <PageHeader title="Settings" />
      <div className="grid gap-8 lg:grid-cols-[11rem_1fr]">
        <nav aria-label="Settings sections" className="hidden lg:block">
          <ul className="sticky top-10 grid gap-0.5 text-[15px]">
            {SECTIONS.map(([id, label]) => (
              <li key={id}>
                <a href={`#${id}`} className={cn("block rounded-lg px-3 py-1.5 text-muted hover:bg-surface-2 hover:text-ink", hash === `#${id}` && "text-ink")}>
                  {label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="grid min-w-0 gap-6">
          <ProfileSection />
          <PasswordSection />
          <PinSection />
          <AppearanceSection />
          <NotificationsSection />
          <Section id="sign-out" title="Sign out" description="Ends your session on this device.">
            <Button variant="secondary" onClick={signOut}>
              <LogOut /> Sign out
            </Button>
          </Section>
        </div>
      </div>
    </div>
  );
}
