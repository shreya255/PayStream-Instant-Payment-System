import { Check, Copy, Download, Share2 } from "lucide-react";
import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { useMe } from "@/lib/auth";
import { formatCents, parseAmount } from "@/lib/money";
import { buildPayUrl } from "@/lib/paylink";

/** A QR code image for `text`, as a data URL. Dark ink on white so every camera reads it. */
function useQrCode(text: string) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    QRCode.toDataURL(text, { width: 640, margin: 2, errorCorrectionLevel: "M", color: { dark: "#0a0a0a", light: "#ffffff" } })
      .then((u) => live && setUrl(u))
      .catch(() => live && setUrl(null));
    return () => {
      live = false;
    };
  }, [text]);
  return url;
}

function useCopy() {
  const [copied, setCopied] = useState<string | null>(null);
  const copy = async (what: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
      toast.success(`${what} copied`);
      setTimeout(() => setCopied((c) => (c === what ? null : c)), 2000);
    } catch {
      toast.error("Couldn't copy. Select the text and copy it instead.");
    }
  };
  return { copied, copy };
}

export default function Receive() {
  const me = useMe();
  const [amountText, setAmountText] = useState("");
  const [note, setNote] = useState("");
  const amount = amountText ? parseAmount(amountText) : null;
  const invalidAmount = amountText !== "" && amount === null;
  const link = buildPayUrl(window.location.origin, { to: me.handle, amountCents: amount ?? undefined, note: note.trim() || undefined });
  const qr = useQrCode(link);
  const { copied, copy } = useCopy();

  const share = async () => {
    const text = amount ? `Pay me ${formatCents(amount)} on PayStream` : `Pay me on PayStream: @${me.handle}`;
    if (navigator.share) {
      try {
        await navigator.share({ title: "PayStream payment request", text, url: link });
      } catch {
        // Closing the share sheet is not an error.
      }
    } else {
      await copy("Payment link", link);
    }
  };

  return (
    <div>
      <PageHeader title="Receive money" description="Share your handle or QR code. Add an amount to request something specific." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,420px)_1fr]">
        <Panel className="flex flex-col items-center overflow-hidden bg-[radial-gradient(420px_circle_at_50%_0%,rgb(255_85_0/.22),transparent)] p-6 text-center">
          <div className="w-full max-w-[300px] rounded-[24px] bg-white p-3 shadow-[0_0_0_1px_#ff7a00,0_20px_80px_-10px_rgb(255_85_0/.55)]">
            {qr ? (
              <img src={qr} alt={`QR code to pay @${me.handle}${amount ? ` ${formatCents(amount)}` : ""}`} className="aspect-square w-full" />
            ) : (
              <Skeleton className="aspect-square w-full" />
            )}
          </div>
          <p className="mt-5 display text-4xl font-semibold">@{me.handle}</p>
          <p className="text-muted">{me.full_name}</p>
          {amount && (
            <p className="mt-3 rounded-lg bg-flow-soft px-3 py-1 text-sm font-medium">
              Requesting {formatCents(amount)}
              {note.trim() && ` for ${note.trim()}`}
            </p>
          )}
          <div className="mt-6 grid w-full grid-cols-2 gap-2">
            <Button variant="secondary" onClick={() => copy("Handle", `@${me.handle}`)}>
              {copied === "Handle" ? <Check /> : <Copy />} Copy handle
            </Button>
            <Button
              variant="secondary"
              disabled={!qr}
              onClick={() => {
                const a = document.createElement("a");
                a.href = qr!;
                a.download = `paystream-${me.handle}${amount ? `-${amount}` : ""}.png`;
                a.click();
              }}
            >
              <Download /> Download QR
            </Button>
            <Button variant="secondary" onClick={() => copy("Payment link", link)}>
              {copied === "Payment link" ? <Check /> : <Copy />} Copy link
            </Button>
            <Button onClick={share}>
              <Share2 /> Share
            </Button>
          </div>
        </Panel>

        <Panel className="h-fit p-6">
          <h2 className="font-semibold">Request a specific amount</h2>
          <p className="mt-1 text-sm text-muted">
            The QR code and link fill in the amount for the payer. They still review it and confirm with their PIN.
          </p>
          <div className="mt-5 grid gap-4">
            <Field label="Amount (optional)" error={invalidAmount ? "Enter an amount like 20 or 20.50." : undefined}>
              {(a) => (
                <div className="relative">
                  <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted">$</span>
                  <Input {...a} inputMode="decimal" className="pl-7" placeholder="0.00" value={amountText} onChange={(e) => setAmountText(e.target.value)} />
                </div>
              )}
            </Field>
            <Field label="What it's for (optional)" hint={`${note.length}/140`}>
              {(a) => <Input {...a} maxLength={140} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Dinner on Friday" />}
            </Field>
            {(amountText || note) && (
              <Button
                variant="quiet"
                className="justify-self-start"
                onClick={() => {
                  setAmountText("");
                  setNote("");
                }}
              >
                Clear request
              </Button>
            )}
          </div>
          <div className="mt-6 border-t border-line pt-4">
            <p className="text-[13px] text-muted">Payment link</p>
            <p className="mt-1 text-sm break-all">{link}</p>
          </div>
        </Panel>
      </div>
    </div>
  );
}
