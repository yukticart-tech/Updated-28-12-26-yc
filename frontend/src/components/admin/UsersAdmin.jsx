import { useState } from "react";
import { ArrowLeft, Search, UserRound } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { inr } from "@/data/brands";

const fmt = (value) => value ? new Date(value).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—";

const Section = ({ title, items, render, testId }) => (
  <section data-testid={testId} className="rounded-2xl border border-[#E2DDD6] bg-white p-4">
    <h3 className="font-display text-lg font-bold text-[#172536]">{title} · {items.length}</h3>
    {items.length === 0 ? <p className="mt-3 text-sm text-[#64748B]">No records.</p> : (
      <div className="mt-3 divide-y divide-[#F1ECE5]">{items.map((item, index) => (
        <div key={item.id || item.click_id || item.transaction_id || index} data-testid={`${testId}-item-${index}`} className="py-3 text-sm">{render(item)}</div>
      ))}</div>
    )}
  </section>
);

const Detail = ({ data, onBack }) => {
  const { profile, balances } = data;
  const profileRows = [["Phone", `+91 ${profile.phone}`], ["Email", profile.email], ["Name", profile.name], ["City", profile.city],
    ["UPI ID", profile.upi_id], ["Age", profile.age], ["Gender", profile.gender], ["Referral", profile.referral_code],
    ["Joined", fmt(profile.created_at)], ["Profile completed", fmt(profile.signup_completed_at)]];
  return (
    <div data-testid="admin-user-detail">
      <button data-testid="admin-user-detail-back" onClick={onBack} className="inline-flex items-center gap-2 text-sm font-semibold text-[#172536]"><ArrowLeft className="h-4 w-4" />Back to search</button>
      <div className="mt-4 flex flex-wrap items-start justify-between gap-4 rounded-2xl border border-[#E2DDD6] bg-white p-5">
        <div><p data-testid="admin-user-detail-id" className="font-display text-2xl font-bold text-[#172536]">{profile.user_id}</p><p data-testid="admin-user-detail-name" className="text-sm text-[#64748B]">{profile.name || "Profile not completed"}</p></div>
        <span data-testid="admin-user-detail-status" className="rounded-full bg-[#E8F5EF] px-3 py-1 text-xs font-semibold text-[#2E936A]">{profile.profile_complete ? "Complete profile" : "Incomplete profile"}</span>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        {[['Pending', balances.pending], ['Confirmed', balances.confirmed], ['Withdrawn', balances.withdrawn]].map(([label, value]) => (
          <div key={label} data-testid={`admin-user-balance-${label.toLowerCase()}`} className="rounded-2xl border border-[#E2DDD6] bg-white p-4"><p className="text-xs text-[#64748B]">{label}</p><p className="mt-1 font-display text-xl font-bold text-[#172536]">{inr(value)}</p></div>
        ))}
      </div>
      <section data-testid="admin-user-profile" className="mt-4 rounded-2xl border border-[#E2DDD6] bg-white p-4">
        <h3 className="font-display text-lg font-bold text-[#172536]">Profile</h3>
        <dl className="mt-3 grid gap-3 sm:grid-cols-2">{profileRows.map(([label, value]) => <div key={label}><dt className="text-xs text-[#64748B]">{label}</dt><dd data-testid={`admin-user-profile-${label.toLowerCase().replaceAll(' ', '-')}`} className="text-sm font-semibold text-[#172536]">{value || "—"}</dd></div>)}</dl>
      </section>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Section title="Wallet transactions" items={data.wallet_transactions} testId="admin-user-wallet-transactions" render={(x) => <><p className="font-semibold text-[#172536]">{x.type} · {inr(x.amount)} · {x.status}</p><p className="text-xs text-[#64748B]">{x.brand_name || x.brand_slug || x.upi_id || "—"} · {fmt(x.created_at)}</p></>} />
        <Section title="Clicks" items={data.clicks} testId="admin-user-clicks" render={(x) => <><p className="font-semibold text-[#172536]">{x.brand_slug} · {x.status}</p><p className="text-xs text-[#64748B]">{x.click_id} · {fmt(x.timestamp)}</p></>} />
        <Section title="Order claims" items={data.order_claims} testId="admin-user-order-claims" render={(x) => <><p className="font-semibold text-[#172536]">{x.store} · {x.order_id}</p><p className="text-xs text-[#64748B]">{inr(x.order_amount ?? x.amount)} · {x.status} · {fmt(x.created_at)}</p></>} />
        <Section title="Withdrawal requests" items={data.withdrawal_requests} testId="admin-user-withdrawals" render={(x) => <><p className="font-semibold text-[#172536]">{inr(x.amount)} · {x.status}</p><p className="text-xs text-[#64748B]">{x.upi_id} · {x.utr || "No UTR"} · {fmt(x.created_at)}</p></>} />
        <Section title="Reviews" items={data.reviews} testId="admin-user-reviews" render={(x) => <><p className="font-semibold text-[#172536]">{x.store} · {x.rating}/5 · {x.status}</p><p className="text-xs text-[#64748B]">{x.comment} · {fmt(x.created_at)}</p></>} />
        <Section title="Gift card orders" items={data.gift_card_orders} testId="admin-user-giftcard-orders" render={(x) => <><p className="font-semibold text-[#172536]">{x.brand_name} · {inr(x.payable_amount)} · {x.payment_status.replaceAll("_", " ")}</p><p className="text-xs text-[#64748B]">{x.order_id} · {x.fulfillment_status} · {fmt(x.created_at)}</p></>} />
      </div>
    </div>
  );
};

export default function UsersAdmin() {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [detail, setDetail] = useState(null);
  const [busy, setBusy] = useState(false);
  const [searched, setSearched] = useState(false);

  const search = async (event) => {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    try { const response = await api.get("/admin/users", { params: { q: query.trim() } }); setResults(response.data); setSearched(true); }
    catch (error) { toast.error(errMsg(error)); }
    setBusy(false);
  };
  const open = async (userId) => {
    setBusy(true);
    try { const response = await api.get(`/admin/users/${userId}`); setDetail(response.data); }
    catch (error) { toast.error(errMsg(error)); }
    setBusy(false);
  };

  if (detail) return <Detail data={detail} onBack={() => setDetail(null)} />;
  return (
    <div data-testid="admin-users-tab">
      <form data-testid="admin-user-search-form" onSubmit={search} className="flex items-center gap-2 rounded-full border border-[#E2DDD6] bg-white px-4 py-2.5">
        <Search className="h-4 w-4 text-[#64748B]" />
        <input data-testid="admin-user-search-input" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search User ID, phone or email" className="min-w-0 flex-1 bg-transparent text-sm text-[#172536] outline-none" />
        <button data-testid="admin-user-search-button" disabled={busy || !query.trim()} className="rounded-full bg-[#172536] px-4 py-2 text-xs font-semibold text-white disabled:opacity-40">{busy ? "Searching…" : "Search"}</button>
      </form>
      <div data-testid="admin-user-search-results" className="mt-4 space-y-2.5">
        {results.map((user) => <button key={user.user_id} data-testid={`admin-user-result-${user.user_id}`} onClick={() => open(user.user_id)} className="flex w-full items-center gap-3 rounded-2xl border border-[#E2DDD6] bg-white p-4 text-left hover:bg-[#FAF6F1]"><UserRound className="h-5 w-5 text-[#2E936A]" /><span className="min-w-0 flex-1"><span className="block font-display font-bold text-[#172536]">{user.user_id} · {user.name || "Incomplete profile"}</span><span className="block truncate text-xs text-[#64748B]">+91 {user.phone}{user.email ? ` · ${user.email}` : ""}</span></span></button>)}
        {!busy && results.length === 0 && <p data-testid="admin-user-search-empty" className="rounded-2xl border border-[#E2DDD6] bg-white p-6 text-center text-sm text-[#64748B]">{searched ? "No users match this search." : "Search by User ID, phone number, or email to view a user."}</p>}
      </div>
    </div>
  );
}