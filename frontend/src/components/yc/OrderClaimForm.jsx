import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, ImageUp } from "lucide-react";
import { toast } from "sonner";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, errMsg } from "@/lib/api";
import { useApp } from "@/context/AppContext";

const field = "w-full rounded-xl border border-[#E2DDD6] bg-white px-3.5 py-2.5 text-sm text-[#172536] outline-none focus:border-[#172536]";
const today = new Date().toISOString().slice(0, 10);

export default function OrderClaimForm() {
  const { bumpWallet } = useApp();
  const [step, setStep] = useState(1);
  const [brands, setBrands] = useState([]);
  const [brandSlug, setBrandSlug] = useState("");
  const [orderDate, setOrderDate] = useState("");
  const [clicks, setClicks] = useState([]);
  const [clickId, setClickId] = useState("");
  const [message, setMessage] = useState("");
  const [orderId, setOrderId] = useState("");
  const [amount, setAmount] = useState("");
  const [product, setProduct] = useState("");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.get("/wallet/order-claims/brands").then((r) => setBrands(r.data)).catch((e) => toast.error(errMsg(e))); }, []);

  const findClicks = async () => {
    setBusy(true);
    try {
      const response = await api.get("/wallet/order-claims/clicks", { params: { brand_slug: brandSlug, order_date: orderDate } });
      setClicks(response.data.clicks); setMessage(response.data.message); setClickId(""); setStep(2);
    } catch (error) { toast.error(errMsg(error)); }
    setBusy(false);
  };

  const chooseFile = (event) => {
    const next = event.target.files?.[0];
    if (!next) return;
    if (!["image/png", "image/jpeg", "image/webp"].includes(next.type) || next.size > 5 * 1024 * 1024) {
      toast.error("Upload a PNG, JPG or WEBP image under 5 MB"); event.target.value = ""; return;
    }
    setFile(next);
  };

  const submit = async (event) => {
    event.preventDefault();
    if (!file || !clickId) return;
    const body = new FormData();
    body.append("brand_slug", brandSlug); body.append("order_date", orderDate); body.append("click_id", clickId);
    body.append("order_id", orderId); body.append("order_amount", amount); body.append("product_name", product); body.append("screenshot", file);
    setBusy(true);
    try {
      await api.post("/wallet/order-claims", body);
      toast.success("Missing cashback claim submitted for review");
      setStep(1); setBrandSlug(""); setOrderDate(""); setClicks([]); setClickId(""); setOrderId(""); setAmount(""); setProduct(""); setFile(null);
      bumpWallet();
    } catch (error) { toast.error(errMsg(error)); }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} data-testid="order-claim-form" className="space-y-3 rounded-2xl bg-white p-4">
      <div className="flex items-center justify-between gap-3"><p className="text-sm font-semibold text-[#172536]">Missing cashback claim</p><span data-testid="order-claim-step" className="text-xs font-semibold text-[#64748B]">Step {step} of 3</span></div>
      {step === 1 && <>
        <label><span className="text-xs font-semibold text-[#64748B]">Order / Transaction Date</span><input data-testid="order-claim-date-input" required type="date" max={today} value={orderDate} onChange={(e) => setOrderDate(e.target.value)} className={`${field} mt-1.5`} /></label>
        <Select value={brandSlug} onValueChange={setBrandSlug}><SelectTrigger data-testid="order-claim-store-select" className="h-11 rounded-xl"><SelectValue placeholder="Cashback store" /></SelectTrigger><SelectContent>{brands.map((brand) => <SelectItem key={brand.slug} value={brand.slug}>{brand.name}</SelectItem>)}</SelectContent></Select>
        <button data-testid="order-claim-find-clicks" type="button" disabled={busy || !orderDate || !brandSlug} onClick={findClicks} className="flex w-full items-center justify-center gap-2 rounded-full bg-[#172536] py-3 text-sm font-semibold text-white disabled:opacity-40">{busy ? "Finding clicks…" : <>Find matching clicks<ArrowRight className="h-4 w-4" /></>}</button>
      </>}
      {step === 2 && <>
        <p data-testid="order-claim-click-message" className={`rounded-xl p-3 text-sm ${clicks.length ? "bg-[#E8F5EF] text-[#276E52]" : "bg-[#FFF4EA] text-[#8A4B22]"}`}>{message}</p>
        <div className="space-y-2">{clicks.map((click) => <button key={click.click_id} data-testid={`order-claim-click-${click.click_id}`} type="button" onClick={() => setClickId(click.click_id)} className={`w-full rounded-xl border p-3 text-left text-sm ${clickId === click.click_id ? "border-[#172536] bg-[#FAF6F1]" : "border-[#E2DDD6] bg-white"}`}><span className="block font-semibold text-[#172536]">{click.click_id}</span><span className="text-xs text-[#64748B]">{new Date(click.timestamp).toLocaleString("en-IN")} · {click.status}</span></button>)}</div>
        <div className="flex gap-2"><button data-testid="order-claim-clicks-back" type="button" onClick={() => setStep(1)} className="flex flex-1 items-center justify-center gap-2 rounded-full border border-[#E2DDD6] py-3 text-sm font-semibold text-[#475569]"><ArrowLeft className="h-4 w-4" />Back</button><button data-testid="order-claim-details-next" type="button" disabled={!clickId} onClick={() => setStep(3)} className="flex flex-1 items-center justify-center gap-2 rounded-full bg-[#172536] py-3 text-sm font-semibold text-white disabled:opacity-40">Continue<ArrowRight className="h-4 w-4" /></button></div>
      </>}
      {step === 3 && <>
        <input data-testid="order-claim-id-input" required minLength={4} placeholder="Order ID" value={orderId} onChange={(e) => setOrderId(e.target.value)} className={field} />
        <input data-testid="order-claim-amount-input" required type="number" min="1" step="0.01" placeholder="Order amount (₹)" value={amount} onChange={(e) => setAmount(e.target.value)} className={field} />
        <input data-testid="order-claim-product-input" required minLength={2} placeholder="Product name" value={product} onChange={(e) => setProduct(e.target.value)} className={field} />
        <label data-testid="order-claim-screenshot-field" className="block rounded-xl border border-dashed border-[#CFC7BC] bg-[#FAF6F1] p-4 text-center"><ImageUp className="mx-auto h-5 w-5 text-[#475569]" /><span className="mt-2 block text-sm font-semibold text-[#172536]">Invoice / Order Screenshot</span><span className="mt-1 block text-xs text-[#64748B]">The screenshot must clearly show the Order ID, Date of Order, and Product Name.</span><input data-testid="order-claim-screenshot-input" required type="file" accept="image/png,image/jpeg,image/webp" onChange={chooseFile} className="mt-3 block w-full text-xs text-[#64748B]" />{file && <span data-testid="order-claim-screenshot-name" className="mt-2 block truncate text-xs font-semibold text-[#2E936A]">{file.name}</span>}</label>
        <div className="flex gap-2"><button data-testid="order-claim-details-back" type="button" onClick={() => setStep(2)} className="flex flex-1 items-center justify-center gap-2 rounded-full border border-[#E2DDD6] py-3 text-sm font-semibold text-[#475569]"><ArrowLeft className="h-4 w-4" />Back</button><button data-testid="order-claim-submit-btn" disabled={busy || !file || !orderId || !amount || !product} className="flex-1 rounded-full bg-[#172536] py-3 text-sm font-semibold text-white disabled:opacity-40">{busy ? "Submitting…" : "Submit claim"}</button></div>
      </>}
    </form>
  );
}