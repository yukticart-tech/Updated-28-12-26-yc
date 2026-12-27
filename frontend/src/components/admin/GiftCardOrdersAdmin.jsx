import { useEffect, useState } from "react";
import { Copy } from "lucide-react";
import { toast } from "sonner";
import { Switch } from "@/components/ui/switch";
import { api, errMsg } from "@/lib/api";
import { inr } from "@/data/brands";

const FILTERS = [["pending_verification", "Pending"], ["verified", "Verified"], ["rejected", "Rejected"], ["", "All"]];
const copy = (value, label) => navigator.clipboard?.writeText(value).then(() => toast.success(`${label} copied`), () => toast.error("Could not copy"));

const OrderRow = ({ order, refresh, readOnly }) => {
  const [notes, setNotes] = useState(order.admin_notes || "");
  const act = async (payload, message) => {
    try { await api.patch(`/admin/gift-cards/orders/${order.order_id}`, { ...payload, admin_notes: notes }); toast.success(message); refresh(); }
    catch (error) { toast.error(errMsg(error)); }
  };
  return (
    <div data-testid={`admin-giftcard-order-${order.order_id}`} className="rounded-2xl border border-[#E2DDD6] bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="font-display font-bold text-[#172536]">{order.brand_name} · {inr(order.denomination)}</p><p className="text-xs text-[#64748B]">{order.order_id} · {order.user_id} · Payable {inr(order.payable_amount)}</p></div><span data-testid={`admin-giftcard-status-${order.order_id}`} className="rounded-full bg-[#F7B282]/40 px-2.5 py-1 text-xs font-semibold text-[#172536]">{order.payment_status.replaceAll("_", " ")} · {order.fulfillment_status}</span></div>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <button data-testid={`admin-giftcard-copy-email-${order.order_id}`} onClick={() => copy(order.delivery_email, "Email")} className="flex items-center justify-between rounded-xl bg-[#FAF6F1] px-3 py-2 text-left text-sm text-[#172536]"><span className="truncate">{order.delivery_email || "No delivery email"}</span><Copy className="h-4 w-4" /></button>
        <button data-testid={`admin-giftcard-copy-utr-${order.order_id}`} disabled={!order.payment_utr} onClick={() => copy(order.payment_utr, "UTR")} className="flex items-center justify-between rounded-xl bg-[#FAF6F1] px-3 py-2 text-left text-sm text-[#172536] disabled:opacity-50"><span>{order.payment_utr || "No UTR"}</span><Copy className="h-4 w-4" /></button>
      </div>
      <textarea data-testid={`admin-giftcard-notes-${order.order_id}`} disabled={readOnly} rows={2} value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Optional admin notes" className="mt-3 w-full rounded-xl border border-[#E2DDD6] px-3 py-2 text-sm text-[#172536] outline-none focus:border-[#172536] disabled:bg-slate-50" />
      {!readOnly && <div className="mt-3 flex flex-wrap gap-2">
        {order.payment_status === "pending_verification" && <><button data-testid={`admin-giftcard-verify-${order.order_id}`} onClick={() => act({ payment_status: "verified" }, "Payment verified")} className="rounded-full bg-[#2E936A] px-4 py-2 text-xs font-semibold text-white">Verify UTR</button><button data-testid={`admin-giftcard-reject-${order.order_id}`} onClick={() => act({ payment_status: "rejected" }, "Payment rejected")} className="rounded-full border border-[#E2DDD6] px-4 py-2 text-xs font-semibold text-[#475569]">Reject</button></>}
        {order.payment_status === "verified" && order.fulfillment_status !== "delivered" && <button data-testid={`admin-giftcard-deliver-${order.order_id}`} onClick={() => act({ fulfillment_status: "delivered" }, "Order marked delivered")} className="rounded-full bg-[#172536] px-4 py-2 text-xs font-semibold text-white">Mark Delivered</button>}
      </div>}
    </div>
  );
};

export default function GiftCardOrdersAdmin({ readOnly = false }) {
  const [settings, setSettings] = useState(null);
  const [status, setStatus] = useState("pending_verification");
  const [orders, setOrders] = useState([]);
  const [version, setVersion] = useState(0);
  const [loading, setLoading] = useState(false);
  useEffect(() => { api.get("/admin/gift-cards/settings").then((response) => setSettings(response.data)).catch((error) => toast.error(errMsg(error))); }, []);
  useEffect(() => {
    let active = true;
    setOrders([]); setLoading(true);
    api.get("/admin/gift-cards/orders", { params: status ? { payment_status: status } : {} })
      .then((response) => { if (active) setOrders(response.data); })
      .catch((error) => { if (active) toast.error(errMsg(error)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [status, version]);
  const toggle = async (enabled) => {
    try { const response = await api.patch("/admin/gift-cards/settings", { manual_enabled: enabled }); setSettings(response.data); toast.success(enabled ? "Manual gift card orders enabled" : "Gift card orders set to Coming soon"); }
    catch (error) { toast.error(errMsg(error)); }
  };
  return (
    <div data-testid="admin-giftcard-orders-tab">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-[#E2DDD6] bg-white p-4"><div><p className="font-display font-bold text-[#172536]">Temporary manual fulfillment</p><p data-testid="admin-giftcard-upi" className="text-xs text-[#64748B]">{settings ? `${settings.manual_upi_name} · ${settings.manual_upi_id}` : "Loading payment settings…"}</p></div><div className="flex items-center gap-3"><span data-testid="admin-giftcard-toggle-status" className="text-sm font-semibold text-[#172536]">{settings?.manual_enabled ? "On" : "Coming soon"}</span><Switch data-testid="admin-giftcard-toggle" checked={!!settings?.manual_enabled} disabled={!settings || readOnly} onCheckedChange={toggle} /></div></div>
      <div className="mt-4 flex flex-wrap gap-2">{FILTERS.map(([value, text]) => <button key={text} data-testid={`admin-giftcard-filter-${text.toLowerCase()}`} onClick={() => setStatus(value)} className={`rounded-full border px-4 py-1.5 text-sm font-semibold ${status === value ? "border-[#172536] bg-[#172536] text-white" : "border-[#E2DDD6] bg-white text-[#475569]"}`}>{text}</button>)}</div>
      <div className="mt-4 space-y-3">{orders.map((order) => <OrderRow key={order.order_id} order={order} readOnly={readOnly} refresh={() => setVersion((value) => value + 1)} />)}{loading && <p data-testid="admin-giftcard-orders-loading" className="rounded-2xl border border-[#E2DDD6] bg-white p-6 text-sm text-[#64748B]">Loading orders…</p>}{!loading && orders.length === 0 && <p data-testid="admin-giftcard-orders-empty" className="rounded-2xl border border-[#E2DDD6] bg-white p-6 text-sm text-[#64748B]">No gift card orders in this view.</p>}</div>
    </div>
  );
}