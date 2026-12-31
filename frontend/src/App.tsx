import { lazy, Suspense } from "react";
import { Navigate, Route, Routes, useSearchParams } from "react-router";
import { AppShell, GuestOnly, RequireAuth } from "./components/AppShell";
import { Skeleton } from "./components/ui/misc";
import { readPayParams, sendSearch } from "./lib/paylink";
import { NotFound } from "./pages/NotFound";

// Sign-in pages carry the form-validation library; load them only when visited.
const Login = lazy(() => import("./pages/Auth").then((m) => ({ default: m.Login })));
const Register = lazy(() => import("./pages/Auth").then((m) => ({ default: m.Register })));
const Landing = lazy(() => import("./pages/Landing").then((m) => ({ default: m.Landing })));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const SendMoney = lazy(() => import("./pages/Send"));
const Receive = lazy(() => import("./pages/Receive"));
const Scan = lazy(() => import("./pages/Scan"));
const Transactions = lazy(() => import("./pages/Transactions"));
const TransactionDetail = lazy(() => import("./pages/TransactionDetail"));
const Beneficiaries = lazy(() => import("./pages/Beneficiaries"));
const Settings = lazy(() => import("./pages/Settings"));
const Admin = lazy(() => import("./pages/Admin"));
const Notifications = lazy(() => import("./pages/Notifications"));
const Insights = lazy(() => import("./pages/Insights"));
const Assistant = lazy(() => import("./pages/Assistant"));
const Fraud = lazy(() => import("./pages/Fraud"));
const Business = lazy(() => import("./pages/Business"));
const Developers = lazy(() => import("./pages/Developers"));
const Checkout = lazy(() => import("./pages/Checkout").then((m) => ({ default: m.Checkout })));
const PaymentLinkPage = lazy(() => import("./pages/Checkout").then((m) => ({ default: m.PaymentLinkPage })));

function PageFallback() {
  return (
    <div className="grid gap-4" role="status" aria-label="Loading">
      <Skeleton className="h-9 w-56" />
      <Skeleton className="h-40 w-full rounded-card" />
      <Skeleton className="h-64 w-full rounded-card" />
    </div>
  );
}

/** /pay?to=… links (from QR codes and the demo shop) open the send flow, prefilled. */
function PayLink() {
  const [params] = useSearchParams();
  const request = readPayParams(params);
  if (!request) return <NotFound code={null} title="This payment link isn't valid" body="It has no PayStream handle to pay. Ask for a new link or QR code." />;
  return <Navigate to={`/send${sendSearch(request)}`} replace />;
}

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Suspense fallback={null}><Landing /></Suspense>} />
      <Route path="/login" element={<Suspense fallback={null}><Login /></Suspense>} />
      <Route path="/register" element={<GuestOnly><Suspense fallback={null}><Register /></Suspense></GuestOnly>} />
      <Route path="/pay" element={<PayLink />} />
      <Route path="/checkout/:id" element={<Suspense fallback={null}><Checkout /></Suspense>} />
      <Route path="/l/:id" element={<Suspense fallback={null}><PaymentLinkPage /></Suspense>} />
      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        {[
          ["/dashboard", <Dashboard />],
          ["/send", <SendMoney />],
          ["/receive", <Receive />],
          ["/scan", <Scan />],
          ["/transactions", <Transactions />],
          ["/transactions/:id", <TransactionDetail />],
          ["/beneficiaries", <Beneficiaries />],
          ["/notifications", <Notifications />],
          ["/settings", <Settings />],
          ["/insights", <Insights />],
          ["/assistant", <Assistant />],
          ["/fraud", <Fraud />],
          ["/business", <Business />],
          ["/developers", <Developers />],
          ["/admin", <Admin />],
        ].map(([path, page]) => (
          <Route key={path as string} path={path as string} element={<Suspense fallback={<PageFallback />}>{page}</Suspense>} />
        ))}
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
