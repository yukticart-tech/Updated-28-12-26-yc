import { useState } from "react";
import { Gift } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { inr } from "@/data/brands";

const fmtDate = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const label = (order) => {
  if (order.fulfillment_status === "delivered") return "Delivered";
  if (order.fulfillment_status === "failed") return "Fulfillment Failed";
  if (order.payment_status === "rejected") return "Rejected";
  if (order.payment_status === "verified") return "Payment Verified";
  if (order.payment_status === "pending_verification") return "Pending Verification";
  return "Awaiting Payment";
};
const pill = (status) => status === "Delivered" ? "bg-[#E8F5EF] text-[#2E936A]" : status === "Rejected" || status === "Fulfillment Failed" ? "bg-slate-100 text-[#64748B]" : "bg-[#F7B282]/40 text-[#172536]";

const OrderDialog = ({ order, onClose }) => {
  const status = order ? label(order) : "";
  return (
    <Dialog open={!!order} onOpenChange={(open) => !open && onClose()}>
      {order && <DialogContent data-testid="giftcard-order-dialog" className="max-w-md rounded-3xl bg-white p-6">
        <DialogHeader className="text-left"><DialogTitle className="font-display text-2xl font-bold text-[#172536]">{order.brand_name} gift card</DialogTitle><DialogDescription className="text-[#64748B]">Order {order.order_id} · {fmtDate(order.created_at)}</DialogDescription></DialogHeader>
        <div className="grid grid-cols-2 gap-3 rounded-2xl bg-[#FAF6F1] p-4 text-sm">
          <div><p className="text-xs text-[#64748B]">Value</p><p data-testid="giftcard-order-value" className="font-semibold text-[#172536]">{inr(order.denomination)}</p></div>
          <div><p className="text-xs text-[#64748B]">Amount</p><p data-testid="giftcard-order-amount" className="font-semibold text-[#172536]">{inr(order.payable_amount)}</p></div>
          <div><p className="text-xs text-[#64748B]">Delivery email</p><p data-testid="giftcard-order-email" className="break-all font-semibold text-[#172536]">{order.delivery_email || "Not submitted"}</p></div>
          <div><p className="text-xs text-[#64748B]">Payment reference</p><p data-testid="giftcard-order-utr" className="font-semibold text-[#172536]">{order.payment_utr || "Not submitted"}</p></div>
        </div>
        <p data-testid="giftcard-order-status" className={`rounded-2xl p-4 text-sm font-semibold ${pill(status)}`}>{status}</p>
        {order.admin_notes && <p data-testid="giftcard-order-notes" className="text-sm text-[#475569]">{order.admin_notes}</p>}
        <p className="text-xs text-[#64748B]">{status === "Delivered" ? `Delivered to ${order.delivery_email}.` : "Manual orders are verified before fulfillment. Status updates appear here."}</p>
      </DialogContent>}
    </Dialog>
  );
};

export default function GiftCardOrders({ orders = [] }) {
  const [open, setOpen] = useState(null);
  return (
    <section data-testid="wallet-orders-panel" className="min-w-0 overflow-hidden rounded-[2rem] border border-[#E2DDD6] bg-white p-5 sm:p-6">
      <h2 className="font-display text-xl font-bold text-[#172536]">My gift card orders</h2>
      <div className="mt-4">
        {orders.length === 0 ? <p data-testid="wallet-orders-empty" className="rounded-2xl bg-[#FAF6F1] p-5 text-sm text-[#64748B]">No gift card orders yet.</p> : (
          <div className="divide-y divide-[#F1ECE5]">{orders.map((order) => {
            const status = label(order);
            return <div key={order.order_id} data-testid={`wallet-order-${order.order_id}`} className="flex min-w-0 flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex min-w-0 items-center gap-3"><span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-[#FAF6F1] text-[#172536]"><Gift className="h-5 w-5" /></span><div className="min-w-0"><p className="truncate font-semibold text-[#172536]">{order.brand_name} · {inr(order.denomination)}</p><p className="truncate text-xs text-[#64748B]">{order.order_id} · Amount {inr(order.payable_amount)}</p></div></div>
              <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 sm:shrink-0 sm:justify-end"><span data-testid={`wallet-order-status-${order.order_id}`} className={`max-w-full whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${pill(status)}`}>{status}</span><button data-testid={`wallet-order-view-${order.order_id}`} onClick={() => setOpen(order)} className="rounded-full bg-[#172536] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#22364d]">View details</button></div>
            </div>;
          })}</div>
        )}
      </div>
      <OrderDialog order={open} onClose={() => setOpen(null)} />
    </section>
  );
}