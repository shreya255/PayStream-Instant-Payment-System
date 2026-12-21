import { Compass } from "lucide-react";
import { Link } from "react-router";
import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui/button";

export function NotFound({
  title = "There's no page here",
  body = "The link may be old or mistyped.",
}: {
  title?: string;
  body?: string;
}) {
  return (
    <div className="flex min-h-dvh flex-col items-center justify-center gap-6 px-6 text-center">
      <Link to="/" aria-label="PayStream AI home">
        <Logo />
      </Link>
      <span className="grid size-14 place-items-center rounded-full bg-flow-soft text-flow" aria-hidden>
        <Compass className="size-6" />
      </span>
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
