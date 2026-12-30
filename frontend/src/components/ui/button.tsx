import { cva, type VariantProps } from "class-variance-authority";
import { Loader2 } from "lucide-react";
import { Slot } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-[11px] font-medium transition-[background-color,border-color,color,box-shadow,transform] duration-200 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-55 [&_svg]:size-[18px] [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "relative isolate overflow-hidden bg-[linear-gradient(180deg,#ff8433,#ff5f05)] font-semibold text-flow-ink shadow-[inset_0_1px_0_rgb(255_255_255/0.35),0_10px_30px_-12px_rgb(255_85_0/0.75)] before:absolute before:inset-0 before:-z-10 before:-translate-x-full before:bg-[linear-gradient(100deg,transparent_20%,rgb(255_255_255/0.45)_50%,transparent_80%)] before:transition-transform before:duration-700 hover:shadow-[inset_0_1px_0_rgb(255_255_255/0.45),0_14px_38px_-10px_rgb(255_85_0/0.95)] hover:before:translate-x-full",
        secondary: "border border-line-strong bg-surface-2 text-ink shadow-[inset_0_1px_0_rgb(255_255_255/0.05)] hover:border-flow/60 hover:bg-surface-3",
        ghost: "text-ink hover:bg-flow-soft",
        quiet: "text-muted hover:bg-surface-2 hover:text-ink",
        danger: "bg-risk text-void hover:brightness-110",
        link: "h-auto px-0 text-flow underline-offset-4 hover:underline",
      },
      size: {
        sm: "h-8 px-3 text-sm",
        md: "h-10 px-4 text-[15px]",
        lg: "h-12 px-5 text-base",
        icon: "size-10",
        "icon-sm": "size-8 [&_svg]:size-4",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

type ButtonProps = ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & { asChild?: boolean; loading?: boolean };

export function Button({ className, variant, size, asChild, loading, children, disabled, ...props }: ButtonProps) {
  const Comp = asChild ? Slot.Root : "button";
  return (
    <Comp
      className={cn(buttonVariants({ variant, size }), className)}
      disabled={asChild ? undefined : disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {asChild ? (
        children
      ) : (
        <>
          {loading && <Loader2 className="animate-spin" aria-hidden />}
          {children}
        </>
      )}
    </Comp>
  );
}
