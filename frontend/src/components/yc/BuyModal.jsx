import { useEffect, useState } from "react";
import { Clock, BookmarkPlus, MessageSquarePlus, ArrowLeft, Copy, CreditCard } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { calc, inr } from "@/data/brands";
import { api, errMsg } from "@/lib/api";
import { useApp } from "@/context/AppContext";
import { BrandMark, StackPill } from "./Logo";
import { POLICY_VERSION } from "@/data/policies";
import { GiftCardInfo, ValidityWarning } from "./GiftCardInfo";
import { ConsentBox, GiftCardAckText } from "./Consent";

const Line = ({ k, v, cls = "", testId }) => (
  <div className="flex justify-between py-2 text-sm"><span className="text-[#64748B]">{k}</span><span data-testid={testId} className={`font-semibold text-[#172536] ${cls}`}>{v}</span></div>
);

export default function BuyModal() {
  const { buy, setBuy, requireAuth, bumpWallet, openReview, user } = useApp();
  const [ack, setAck] = useState(false);
  const [tried, setTried] = useState(false);
  const [config, setConfig] = useState(null);
  const [order, setOrder] = useState(null);
  const [email, setEmail] = useState("");
  const [utr, setUtr] = useState("");
  const [busy, setBusy] = useState(false);
  const key = buy ? `${buy.brand.slug}-${buy.face}` : "";
  useEffect(() => {
    setAck(false); setTried(false); setOrder(null); setUtr(""); setEmail(user?.email || ""); setConfig(null);
    if (buy) api.get("/gift-cards/config").then((response) => setConfig(response.data)).catch(() => setConfig({ enabled: false }));
  }, [key, user?.email, buy]);
  if (!buy) return null;
  const { brand, face } = buy;
  const r = calc(face, brand.gc, brand.cb, brand.stackable);

  const saveInterest = () => {
    if (!ack) { setTried(true); return; }
    requireAuth(async () => {
    try {
      await api.post("/wallet/selections", { brand: brand.name, face_value: face, acknowledge_giftcard: true, policy_version: POLICY_VERSION });
      bumpWallet();
      toast.success(`Saved. We'll keep your ${brand.name} ${inr(face)} pick in your Wallet.`);
      setBuy(null);
    } catch (e) { toast.error(errMsg(e)); }
    });
  };

  const proceed = () => {
    if (!ack) { setTried(true); return; }
    requireAuth(async () => {
      setBusy(true);
      try {
        const response = await api.post("/gift-cards/orders", { brand_slug: brand.slug, denomination: face, quantity: 1 });
        setOrder(response.data);
      } catch (error) { toast.error(errMsg(error)); }
      setBusy(false);
    });
  };

  const submitPayment = async () => {
    if (!email.trim() || !/^\d{12}$/.test(utr)) return;
    setBusy(true);
    try {
      await api.post(`/gift-cards/orders/${order.order_id}/submit-payment`, { delivery_email: email.trim(), payment_utr: utr });
      bumpWallet();
      toast.success("Payment submitted for verification");
      setBuy(null);
    } catch (error) { toast.error(errMsg(error)); }
    setBusy(false);
  };

  if (order) return (
    <Dialog open onOpenChange={(open) => !open && setBuy(null)}>
      <DialogContent data-testid="buy-giftcard-payment-modal" className="max-h-[92vh] max-w-lg overflow-y-auto rounded-3xl bg-white p-7">
        <DialogHeader className="text-left"><DialogTitle className="font-display text-2xl font-bold text-[#172536]">Pay for your {brand.name} gift card</DialogTitle><DialogDescription className="text-[#64748B]">Order {order.order_id}</DialogDescription></DialogHeader>
        <div className="divide-y divide-[#F1ECE5] rounded-2xl border border-[#E2DDD6] px-4 py-1">
          <Line k="Gift card value" v={inr(order.denomination)} testId="buy-payment-denomination" />
          <Line k={`Discount (${order.discount_percent}%)`} v={`-${inr(order.denomination - order.payable_amount)}`} testId="buy-payment-discount" />
          <Line k="Payable amount" v={inr(order.payable_amount)} cls="text-[#2E936A]" testId="buy-payment-payable" />
        </div>
        <div data-testid="buy-payment-upi" className="rounded-2xl bg-[#FAF6F1] p-4">
          <p className="text-xs text-[#64748B]">Pay this exact amount to</p><p data-testid="buy-payment-upi-name" className="mt-1 font-semibold text-[#172536]">{config.manual_upi_name}</p>
          <div className="mt-2 flex items-center justify-between gap-3"><p data-testid="buy-payment-upi-id" className="font-receipt text-lg font-bold text-[#172536]">{config.manual_upi_id}</p><button data-testid="buy-payment-copy-upi" onClick={() => navigator.clipboard?.writeText(config.manual_upi_id).then(() => toast.success("UPI ID copied"))} aria-label="Copy UPI ID" className="rounded-full p-2 text-[#475569] hover:bg-white"><Copy className="h-4 w-4" /></button></div>
        </div>
        <p className="text-sm text-[#475569]">Temporary manual fulfillment is active while payment gateway and provider-account integrations are completed. Your payment is verified before the gift card is delivered by email.</p>
        <label><span className="text-xs font-semibold text-[#64748B]">Delivery Email</span><input data-testid="buy-payment-email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" className="mt-1.5 w-full rounded-xl border border-[#E2DDD6] bg-white px-3.5 py-2.5 text-sm text-[#172536] outline-none focus:border-[#172536]" /></label>
        <label><span className="text-xs font-semibold text-[#64748B]">UPI UTR / Reference Number</span><input data-testid="buy-payment-utr" inputMode="numeric" maxLength={12} required value={utr} onChange={(event) => setUtr(event.target.value.replace(/\D/g, "").slice(0, 12))} placeholder="12-digit reference number" className="mt-1.5 w-full rounded-xl border border-[#E2DDD6] bg-white px-3.5 py-2.5 text-sm text-[#172536] outline-none focus:border-[#172536]" /></label>
        <button data-testid="buy-payment-submit" disabled={busy || !email.trim() || !/^\d{12}$/.test(utr)} onClick={submitPayment} className="flex items-center justify-center gap-2 rounded-full bg-[#172536] py-3.5 text-sm font-semibold text-white disabled:opacity-40"><CreditCard className="h-4 w-4" />{busy ? "Submitting…" : "Submit payment for verification"}</button>
        <button data-testid="buy-payment-back" disabled={busy} onClick={() => setOrder(null)} className="inline-flex items-center justify-center gap-2 text-sm font-semibold text-[#475569]"><ArrowLeft className="h-4 w-4" />Back</button>
      </DialogContent>
    </Dialog>
  );

  return (
    <Dialog open onOpenChange={(o) => !o && setBuy(null)}>
      <DialogContent data-testid="buy-giftcard-modal" className="max-h-[92vh] max-w-lg overflow-y-auto rounded-3xl bg-white p-7">
        <DialogHeader className="text-left">
          <div className="flex items-center gap-3">
            <BrandMark brand={brand} size="lg" />
            <div>
              <DialogTitle data-testid="buy-modal-brand" className="font-display text-2xl font-bold text-[#172536]">{brand.name} Gift Card</DialogTitle>
              <div className="mt-1"><StackPill stackable={brand.stackable} /></div>
            </div>
          </div>
          <DialogDescription className="sr-only">Gift card price breakdown</DialogDescription>
        </DialogHeader>
        <div>
          <p className="text-sm font-medium text-[#172536]">Face value</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {brand.denoms.map((d) => (
              <button key={d} data-testid={`buy-modal-denom-${d}`} onClick={() => setBuy({ brand, face: d })}
                className={`rounded-full border px-4 py-2 text-sm font-semibold transition-colors ${d === face ? "border-[#172536] bg-[#172536] text-white" : "border-[#E2DDD6] text-[#475569] hover:border-[#172536]"}`}>{inr(d)}</button>
            ))}
          </div>
        </div>
        <div className="divide-y divide-[#F1ECE5] rounded-2xl border border-[#E2DDD6] px-4 py-1">
          <Line k="Face value" v={inr(face)} testId="buy-modal-face-value" />
          <Line k={`Discount (${brand.gc}%)`} v={`-${inr(r.discount)}`} testId="buy-modal-discount" />
          <Line k="You would pay" v={inr(r.pay)} testId="buy-modal-you-pay" />
          <Line k={brand.stackable ? `Estimated cashback (${brand.cb}%)` : "Cashback"} v={brand.stackable ? `+${inr(r.cashback)}` : "Not stacked"} cls={brand.stackable ? "text-[#2E936A]" : "text-[#64748B]"} testId="buy-modal-cashback" />
          <Line k="Total savings" v={inr(r.saved)} cls="rounded bg-[#F7B282]/40 px-1.5" testId="buy-modal-total-savings" />
        </div>
        <GiftCardInfo brand={brand} face={face} pay={r.pay} testId="buy-modal-info" />
        <ValidityWarning />
        <div data-testid="buy-modal-prelive-notice" className="flex gap-3 rounded-2xl bg-[#FAF6F1] p-4 text-sm text-[#172536]">
          <Clock className="mt-0.5 h-5 w-5 shrink-0 text-[#2E936A]" />
          {config?.enabled ? <p><b>Temporary manual fulfillment is available.</b> Proceed to pay by UPI, submit the 12-digit reference number, and receive the verified gift card at your delivery email.</p>
            : <p><b>Gift card payments are coming soon.</b> We’re integrating payment gateways and provider accounts for faster, reliable delivery. A temporary managed process is being prepared to avoid delays during this transition.</p>}
        </div>
        <ConsentBox id="gc-ack" testId="buy-modal-ack-checkbox" checked={ack} onChange={(v) => { setAck(v); setTried(false); }}
          error={tried && !ack ? "Please confirm you've read this before continuing." : ""}><GiftCardAckText /></ConsentBox>
        <div className="grid gap-2.5">
          {config?.enabled ? <button data-testid="buy-modal-proceed-payment-btn" onClick={proceed} disabled={busy} aria-disabled={!ack}
            className={`flex items-center justify-center gap-2 rounded-full bg-[#172536] py-3.5 text-sm font-semibold text-white transition-opacity hover:bg-[#22364d] ${ack && !busy ? "" : "cursor-not-allowed opacity-50"}`}><CreditCard className="h-4 w-4" />{busy ? "Creating order…" : "Proceed to payment"}</button>
            : <button data-testid="buy-modal-save-interest-btn" onClick={saveInterest} aria-disabled={!ack}
              className={`flex items-center justify-center gap-2 rounded-full bg-[#172536] py-3.5 text-sm font-semibold text-white transition-opacity hover:bg-[#22364d] ${ack ? "" : "cursor-not-allowed opacity-50"}`}><BookmarkPlus className="h-4 w-4" />Save my interest</button>}
          <div className="grid grid-cols-2 gap-2.5">
            <button data-testid="buy-modal-leave-review-btn" onClick={openReview}
              className="flex items-center justify-center gap-2 rounded-full border border-[#E2DDD6] py-3 text-sm font-semibold text-[#172536] hover:border-[#172536]"><MessageSquarePlus className="h-4 w-4" />Leave a review</button>
            <button data-testid="buy-modal-continue-browsing-btn" onClick={() => setBuy(null)}
              className="flex items-center justify-center gap-2 rounded-full border border-[#E2DDD6] py-3 text-sm font-semibold text-[#172536] hover:border-[#172536]"><ArrowLeft className="h-4 w-4" />Continue browsing</button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
