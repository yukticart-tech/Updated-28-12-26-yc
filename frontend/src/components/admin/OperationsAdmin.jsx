import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { inr } from "@/data/brands";

const Empty = ({ text, id }) => <p data-testid={id} className="rounded-2xl border border-[#E2DDD6] bg-white p-6 text-sm text-[#64748B]">{text}</p>;

export const ClicksAdmin = () => {
  const [items, setItems] = useState([]);
  useEffect(() => { api.get("/admin/clicks").then((r) => setItems(r.data)).catch((e) => toast.error(errMsg(e))); }, []);
  return <div data-testid="admin-clicks-list" className="space-y-2">{items.map((item) => <div key={item.click_id} className="rounded-xl border border-[#E2DDD6] bg-white p-3"><p className="text-sm font-semibold text-[#172536]">{item.brand_slug} · {item.status}</p><p className="break-all text-xs text-[#64748B]">{item.click_id} · {item.user_id} · {new Date(item.timestamp).toLocaleString("en-IN")}</p></div>)}{items.length === 0 && <Empty id="admin-clicks-empty" text="No tracked clicks." />}</div>;
};

export const PostbacksAdmin = () => {
  const [items, setItems] = useState([]);
  useEffect(() => { api.get("/admin/postback-logs").then((r) => setItems(r.data)).catch((e) => toast.error(errMsg(e))); }, []);
  return <div data-testid="admin-postbacks-list" className="space-y-2">{items.map((item) => <div key={item.id} className="rounded-xl border border-[#E2DDD6] bg-white p-3"><p className="text-sm font-semibold text-[#172536]">{item.network_name} · {item.processing_status}</p><p className="text-xs text-[#64748B]">{item.transaction_id || "No transaction ID"} · {new Date(item.received_at).toLocaleString("en-IN")}</p></div>)}{items.length === 0 && <Empty id="admin-postbacks-empty" text="No postback logs." />}</div>;
};

const Withdrawal = ({ item, refresh, readOnly }) => {
  const [utr, setUtr] = useState(item.utr || "");
  const act = async (action) => { try { await api.post(`/admin/withdrawals/${item.id}/${action}`, action === "mark-paid" ? { utr } : {}); toast.success("Withdrawal updated"); refresh(); } catch (e) { toast.error(errMsg(e)); } };
  return <div data-testid={`admin-withdrawal-${item.id}`} className="rounded-xl border border-[#E2DDD6] bg-white p-4"><p className="font-display font-bold text-[#172536]">{inr(item.amount)} · {item.status}</p><p className="text-xs text-[#64748B]">{item.user_id} · {item.upi_id}</p>{!readOnly && <div className="mt-3 flex flex-wrap gap-2">{item.status === "requested" && <><button data-testid={`admin-withdrawal-approve-${item.id}`} onClick={() => act("approve")} className="rounded-full bg-[#2E936A] px-4 py-2 text-xs font-semibold text-white">Approve</button><button data-testid={`admin-withdrawal-reject-${item.id}`} onClick={() => act("reject")} className="rounded-full border border-[#E2DDD6] px-4 py-2 text-xs font-semibold text-[#475569]">Reject</button></>}{item.status === "approved" && <><input data-testid={`admin-withdrawal-utr-${item.id}`} value={utr} onChange={(e) => setUtr(e.target.value)} placeholder="UTR" className="rounded-full border border-[#E2DDD6] px-3 py-2 text-xs" /><button data-testid={`admin-withdrawal-paid-${item.id}`} onClick={() => act("mark-paid")} className="rounded-full bg-[#172536] px-4 py-2 text-xs font-semibold text-white">Mark paid</button></>}</div>}</div>;
};

export const WithdrawalsAdmin = ({ readOnly = false }) => {
  const [items, setItems] = useState([]); const [version, setVersion] = useState(0);
  useEffect(() => { api.get("/admin/withdrawals").then((r) => setItems(r.data)).catch((e) => toast.error(errMsg(e))); }, [version]);
  return <div data-testid="admin-withdrawals-list" className="space-y-2">{items.map((item) => <Withdrawal key={item.id} item={item} readOnly={readOnly} refresh={() => setVersion((v) => v + 1)} />)}{items.length === 0 && <Empty id="admin-withdrawals-empty" text="No withdrawal requests." />}</div>;
};