import jsQR from "jsqr";
import { Camera, CameraOff, ImageUp, Keyboard } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/misc";
import { parseScanned, sendSearch } from "@/lib/paylink";
import { cn } from "@/lib/utils";

const MAX_SIDE = 800; // decode a downscaled frame: faster, and plenty for a QR code

function decode(source: CanvasImageSource, width: number, height: number, canvas: HTMLCanvasElement, thorough: boolean): string | null {
  const scale = Math.min(1, MAX_SIDE / Math.max(width, height));
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  return jsQR(image.data, image.width, image.height, { inversionAttempts: thorough ? "attemptBoth" : "dontInvert" })?.data ?? null;
}

function cameraError(err: unknown): string {
  const name = (err as DOMException)?.name;
  if (!window.isSecureContext) return "The camera only works over a secure (https) connection. Upload a photo of the code instead.";
  if (name === "NotAllowedError") return "Camera access is blocked. Allow it in your browser's site settings, or upload a photo of the code.";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "No camera found. Upload a photo of the code instead.";
  if (name === "NotReadableError") return "Another app is using the camera. Close it, or upload a photo of the code.";
  return "Couldn't start the camera. Upload a photo of the code instead.";
}

export default function Scan() {
  const navigate = useNavigate();
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(document.createElement("canvas"));
  const streamRef = useRef<MediaStream | null>(null);
  const frameRef = useRef(0);
  const [scanning, setScanning] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  const stop = useCallback(() => {
    cancelAnimationFrame(frameRef.current);
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    setScanning(false);
  }, []);

  useEffect(() => stop, [stop]); // release the camera on leaving the page

  /** Returns true when the text was a PayStream code and the send page is opening. */
  const handle = useCallback(
    (text: string) => {
      const result = parseScanned(text, window.location.origin);
      if (!result.ok) {
        setError(result.reason);
        return false;
      }
      stop();
      navigate(`/send${sendSearch(result.request)}`);
      return true;
    },
    [navigate, stop],
  );

  const start = async () => {
    setError(null);
    setStarting(true);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      streamRef.current = stream;
      const video = videoRef.current!;
      video.srcObject = stream;
      await video.play();
      setScanning(true);
      let lastRejected = "";
      const tick = () => {
        if (!streamRef.current) return;
        if (video.readyState >= video.HAVE_ENOUGH_DATA) {
          const text = decode(video, video.videoWidth, video.videoHeight, canvasRef.current, false);
          // Keep scanning past a code that isn't PayStream's, without re-reporting it every frame.
          if (text && text !== lastRejected && !handle(text)) lastRejected = text;
        }
        frameRef.current = requestAnimationFrame(tick);
      };
      frameRef.current = requestAnimationFrame(tick);
    } catch (err) {
      stop();
      setError(cameraError(err));
    } finally {
      setStarting(false);
    }
  };

  const readFile = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    if (!file.type.startsWith("image/")) {
      setError("That file isn't an image. Choose a photo or screenshot of the QR code.");
      return;
    }
    try {
      const bitmap = await createImageBitmap(file);
      const text = decode(bitmap, bitmap.width, bitmap.height, canvasRef.current, true);
      bitmap.close();
      if (!text) setError("No QR code found in that image. Try a sharper photo with the whole code in view.");
      else handle(text);
    } catch {
      setError("Couldn't read that image. Try a PNG or JPEG.");
    }
  };

  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Scan and pay" description="Scan a PayStream QR code to open a payment. You'll review it before anything is sent." />
      <Panel className="overflow-hidden">
        <div className="relative aspect-square bg-[#120e1f] sm:aspect-[4/3]">
          <video ref={videoRef} className={cn("size-full object-cover", !scanning && "invisible")} muted playsInline aria-label="Camera view" />
          {scanning ? (
            <div className="pointer-events-none absolute inset-0 grid place-items-center" aria-hidden>
              <div className="size-[62%] max-w-72 rounded-3xl border-2 border-white/80 shadow-[0_0_0_9999px_rgba(18,14,31,0.45)]" />
            </div>
          ) : (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-4 p-6 text-center text-[#ece8f6]">
              <CameraOff className="size-8 opacity-70" aria-hidden />
              <p className="max-w-xs text-sm opacity-80">The camera stays off until you start scanning.</p>
              <Button onClick={start} loading={starting} className="bg-[#a08cf0] text-[#14111d] hover:bg-[#b3a2f4]">
                <Camera /> Start camera
              </Button>
            </div>
          )}
        </div>
        <div className="grid gap-4 p-5">
          {scanning && (
            <div className="flex items-center justify-between gap-3">
              <p className="text-sm text-muted" role="status">
                Point the camera at a PayStream QR code.
              </p>
              <Button variant="secondary" size="sm" onClick={stop}>
                Stop camera
              </Button>
            </div>
          )}
          {error && (
            <p role="alert" className="rounded-xl bg-risk-soft px-4 py-3 text-sm text-risk">
              {error}
            </p>
          )}
          <label
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              void readFile(e.dataTransfer.files[0]);
            }}
            className={cn(
              "flex cursor-pointer flex-col items-center gap-1 rounded-xl border-2 border-dashed border-line-strong px-4 py-6 text-center transition-colors focus-within:border-flow hover:bg-surface-2",
              dragging && "border-flow bg-flow-soft",
            )}
          >
            <ImageUp className="size-5 text-flow" aria-hidden />
            <span className="font-medium">Upload a photo of the code</span>
            <span className="text-[13px] text-muted">or drop an image here</span>
            <input
              type="file"
              accept="image/*"
              className="sr-only"
              onChange={(e) => {
                void readFile(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
        </div>
      </Panel>
      <p className="mt-4 text-center text-sm text-muted">
        No code?{" "}
        <Link to="/send" className="font-medium text-flow hover:underline">
          <Keyboard className="mr-1 inline size-4 align-[-3px]" aria-hidden />
          Enter a handle instead
        </Link>
      </p>
    </div>
  );
}
