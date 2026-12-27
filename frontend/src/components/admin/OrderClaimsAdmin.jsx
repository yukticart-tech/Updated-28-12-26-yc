import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { inr } from "@/data/brands";

const ClaimScreenshot = ({ claim }) => {
  const [url, setUrl] = useState("");
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true; let objectUrl = "";
    setFailed(false); setUrl("");
    const endpoint = claim.screenshot_url?.replace(/^\/api/, "");
    if (endpoint) api.get(endpoint, { responseType: "blob" }).then((response) => {
      objectUrl = URL.createObjectURL(response.data); if (active) setUrl(objectUrl);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [claim.screenshot_url, retry]);
  if (!claim.screenshot_url) return <p className="text-xs text-[#64748B]">No screenshot on this legacy claim.</p>;
  if (failed) return <button data-testid={`admin-claim-screenshot-retry-${claim.id}`} onClick={() => setRetry((value) => value + 1)} className="rounded-xl border border-[#E2DDD6] p-3 text-xs font-semibold text-[#475569]">Screenshot could not load · Retry</button>;
  if (!url) return <p className="text-xs text-[#64748B]">Loading screenshot…</p>;
  return <a data-testid={`admin-claim-screenshot-${claim.id}`} href={url} target="_blank" rel="noreferrer" className="group block"><img src={url} alt={`Order screenshot for ${claim.order_id}`} className="aspect-[16/9] w-full rounded-xl border border-[#E2DDD6] object-contain" /><span className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-[#475569]">Open full screenshot<ExternalLink className="h-3 w-3" /></span></a>;
};

const ClaimRow = ({ claim, onDone, readOnly }) => {
  const [notes, setNotes] = useState(claim.admin_notes || "");
  const act = async (action) => {
    try { await api.post(`/admin/order-claims/${claim.id}/${action}`, { admin_notes: notes }); toast.success(`Claim ${action}d`); onDone(claim.id); }
    catch (error) { toast.error(errMsg(error)); }
  };
  return (
    <div data-testid={`admin-claim-${claim.id}`} className="grid gap-4 rounded-2xl border border-[#E2DDD6] bg-white p-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="min-w-0"><div className="flex flex-wrap items-start justify-between gap-2"><div><p className="font-display font-bold text-[#172536]">{claim.store} · {claim.product_name || "Legacy claim"}</p><p className="text-xs text-[#64748B]">{claim.user_phone} · {claim.brand_slug}</p></div><span className="rounded-full bg-[#F7B282]/40 px-2.5 py-1 text-xs font-semibold text-[#172536]">{claim.status}</span></div>
        <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2"><div><dt className="text-xs text-[#64748B]">Order ID</dt><dd data-testid={`admin-claim-order-id-${claim.id}`} className="font-semibold text-[#172536]">{claim.order_id}</dd></div><div><dt className="text-xs text-[#64748B]">Order amount</dt><dd className="font-semibold text-[#172536]">{inr(claim.order_amount ?? claim.amount)}</dd></div><div><dt className="text-xs text-[#64748B]">Order date</dt><dd data-testid={`admin-claim-date-${claim.id}`} className="font-semibold text-[#172536]">{claim.order_date || "—"}</dd></div><div><dt className="text-xs text-[#64748B]">Click ID</dt><dd data-testid={`admin-claim-click-${claim.id}`} className="break-all font-semibold text-[#172536]">{claim.click_id || "—"}</dd></div></dl>
        <textarea data-testid={`admin-claim-notes-${claim.id}`} disabled={readOnly} rows={2} value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Optional admin notes" className="mt-3 w-full rounded-xl border border-[#E2DDD6] px-3 py-2 text-sm text-[#172536] outline-none focus:border-[#172536] disabled:bg-slate-50" />
        {!readOnly && <div className="mt-3 flex gap-2"><button data-testid={`admin-claim-approve-${claim.id}`} onClick={() => act("approve")} className="rounded-full bg-[#2E936A] px-4 py-2 text-xs font-semibold text-white">Approve</button><button data-testid={`admin-claim-reject-${claim.id}`} onClick={() => act("reject")} className="rounded-full border border-[#E2DDD6] px-4 py-2 text-xs font-semibold text-[#475569]">Reject</button></div>}
      </div>
      <ClaimScreenshot claim={claim} />
    </div>
  );
};

export default function OrderClaimsAdmin({ readOnly = false }) {
  const [claims, setClaims] = useState([]);
  useEffect(() => { api.get("/admin/order-claims", { params: { status: "Under review" } }).then((response) => setClaims(response.data)).catch((error) => toast.error(errMsg(error))); }, []);
  return <div data-testid="admin-order-claims" className="space-y-3">{claims.map((claim) => <ClaimRow key={claim.id} claim={claim} readOnly={readOnly} onDone={(id) => setClaims((items) => items.filter((item) => item.id !== id))} />)}{claims.length === 0 && <p data-testid="admin-order-claims-empty" className="rounded-2xl border border-[#E2DDD6] bg-white p-6 text-sm text-[#64748B]">No claims waiting for review.</p>}</div>;
}