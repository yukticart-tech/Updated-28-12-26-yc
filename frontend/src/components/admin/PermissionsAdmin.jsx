import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";

const SECTIONS = [["users", "Users"], ["brands", "Brands"], ["clicks", "Clicks"], ["postbacks", "Postbacks"], ["claims", "Claims"], ["withdrawals", "Withdrawals"], ["gift_cards", "Gift Cards"], ["content", "Content"], ["reviews", "Reviews"], ["permissions", "Permissions"]];
const empty = Object.fromEntries(SECTIONS.map(([key]) => [key, "none"]));

export default function PermissionsAdmin() {
  const [identifier, setIdentifier] = useState("");
  const [record, setRecord] = useState(null);
  const [permissions, setPermissions] = useState(empty);
  const [assigned, setAssigned] = useState([]);
  const loadAssigned = () => api.get("/admin/permissions").then((response) => setAssigned(response.data)).catch((error) => toast.error(errMsg(error)));
  useEffect(() => { api.get("/admin/permissions").then((response) => setAssigned(response.data)).catch((error) => toast.error(errMsg(error))); }, []);
  const lookup = async (value = identifier) => {
    if (!value.trim()) return;
    try { const response = await api.get("/admin/permissions", { params: { identifier: value.trim() } }); const next = response.data[0]; setRecord(next); setPermissions(next.permissions); setIdentifier(next.user_id); }
    catch (error) { toast.error(errMsg(error)); }
  };
  const save = async () => {
    try { const response = await api.put("/admin/permissions", { identifier: record.user_id, permissions }); setRecord(response.data); setPermissions(response.data.permissions); loadAssigned(); toast.success("Permissions updated"); }
    catch (error) { toast.error(errMsg(error)); }
  };
  return (
    <div data-testid="admin-permissions-tab">
      <div className="flex items-center gap-2 rounded-full border border-[#E2DDD6] bg-white px-4 py-2.5"><Search className="h-4 w-4 text-[#64748B]" /><input data-testid="permission-user-search" value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder="User ID, phone or email" className="min-w-0 flex-1 bg-transparent text-sm text-[#172536] outline-none" /><button data-testid="permission-user-search-button" onClick={() => lookup()} className="rounded-full bg-[#172536] px-4 py-2 text-xs font-semibold text-white">Find user</button></div>
      {record && <section data-testid="permission-editor" className="mt-4 rounded-2xl border border-[#E2DDD6] bg-white p-4"><div><p data-testid="permission-user-id" className="font-display text-lg font-bold text-[#172536]">{record.user_id} · {record.name || "Incomplete profile"}</p><p className="text-xs text-[#64748B]">+91 {record.phone}{record.email ? ` · ${record.email}` : ""}</p></div><div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{SECTIONS.map(([key, label]) => <label key={key} className="rounded-xl bg-[#FAF6F1] p-3"><span className="text-xs font-semibold text-[#64748B]">{label}</span><select data-testid={`permission-level-${key}`} value={permissions[key]} onChange={(e) => setPermissions((current) => ({ ...current, [key]: e.target.value }))} className="mt-1.5 w-full rounded-lg border border-[#E2DDD6] bg-white px-2 py-2 text-sm text-[#172536]"><option value="none">No access</option><option value="view">View</option><option value="edit">Edit</option></select></label>)}</div><button data-testid="permission-save-button" onClick={save} className="mt-4 rounded-full bg-[#2E936A] px-5 py-2.5 text-sm font-semibold text-white">Save permissions</button></section>}
      <section data-testid="permission-assigned-list" className="mt-4 space-y-2"><h3 className="font-display text-lg font-bold text-[#172536]">Assigned users</h3>{assigned.map((item) => <button key={item.user_id} data-testid={`permission-assigned-${item.user_id}`} onClick={() => lookup(item.user_id)} className="flex w-full items-center justify-between rounded-xl border border-[#E2DDD6] bg-white p-3 text-left"><span><span className="block text-sm font-semibold text-[#172536]">{item.user_id} · {item.name || item.phone}</span><span className="text-xs text-[#64748B]">{Object.values(item.permissions).filter((value) => value !== "none").length} sections assigned</span></span><span className="text-xs font-semibold text-[#2E936A]">Edit</span></button>)}</section>
    </div>
  );
}