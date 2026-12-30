import { Link } from "react-router";
import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui/button";

export function NotFound({
  title = "There's no page here",
  body = "The link may be old or mistyped.",
  code = "404",
}: {
  title?: string;
  body?: string;
  code?: string | null;
}) {
  return (
    <div className="flex min-h-dvh flex-col items-center justify-center gap-6 px-6 text-center">
      <Link to="/" aria-label="PayStream AI home">
        <Logo />
      </Link>
      {code && (
        <p className="molten display text-[clamp(6rem,22vw,13rem)] leading-[.85] font-bold" aria-hidden>
          {code}
        </p>
      )}
      <div>
        <h1 className="text-2xl font-semibold">{title}</h1>
        <p className="mt-2 text-muted">{body}</p>
      </div>
      <Button asChild>
        <Link to="/dashboard">Go to your dashboard</Link>
      </Button>
    </div>
  );
}
