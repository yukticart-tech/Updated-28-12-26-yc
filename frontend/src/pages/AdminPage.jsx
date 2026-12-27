import { useCallback, useEffect, useMemo, useState } from "react";
import { Lock, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, errMsg } from "@/lib/api";
import { useApp } from "@/context/AppContext";
import { useCatalog } from "@/context/CatalogContext";
import AdminModeration from "@/components/yc/AdminModeration";
import BrandsAdmin from "@/components/admin/BrandsAdmin";
import { CategoriesAdmin, SectionsAdmin } from "@/components/admin/ContentAdmin";
import SpotlightAdmin from "@/components/admin/SpotlightAdmin";
import OrderClaimsAdmin from "@/components/admin/OrderClaimsAdmin";
import UsersAdmin from "@/components/admin/UsersAdmin";
import GiftCardOrdersAdmin from "@/components/admin/GiftCardOrdersAdmin";
import PermissionsAdmin from "@/components/admin/PermissionsAdmin";
import { ClicksAdmin, PostbacksAdmin, WithdrawalsAdmin } from "@/components/admin/OperationsAdmin";

const TABS = [["users", "Users", "users"], ["brands", "Brands", "brands"], ["giftcards", "Gift Card Orders", "gift_cards"],
  ["clicks", "Clicks", "clicks"], ["postbacks", "Postbacks", "postbacks"], ["withdrawals", "Withdrawals", "withdrawals"],
  ["spotlight", "Brand Spotlight", "content"], ["sections", "Home Sections", "content"], ["categories", "Categories", "content"],
  ["reviews", "Reviews", "reviews"], ["claims", "Order Claims", "claims"]];
const trig = "rounded-full px-4 py-2 text-sm font-semibold text-[#475569] data-[state=active]:bg-[#172536] data-[state=active]:text-white data-[state=active]:shadow-none dark:data-[state=active]:bg-[#F7B282] dark:data-[state=active]:text-[#172536]";

const Gate = ({ title, text, action }) => <main data-testid="admin-gate" className="mx-auto max-w-xl px-5 pb-24 pt-36 text-center"><span className="mx-auto grid h-14 w-14 place-items-center rounded-full bg-[#FFF4EA] text-[#172536]"><Lock className="h-6 w-6" /></span><h1 className="mt-5 font-display text-3xl font-bold text-[#172536]">{title}</h1><p className="mt-3 text-[#475569]">{text}</p>{action}</main>;

const AccessSection = ({ level, children }) => <div>{level === "view" && <p data-testid="admin-readonly-notice" className="mb-3 rounded-xl bg-[#FFF4EA] p-3 text-sm text-[#8A4B22]">View-only access. Editing actions are disabled.</p>}{children}</div>;

export default function AdminPage() {
  const { user, requireAuth } = useApp();
  const { refresh } = useCatalog();
  const [data, setData] = useState(null);
  const [spot, setSpot] = useState(null);
  const permissions = useMemo(() => user?.admin_permissions || {}, [user?.admin_permissions]);
  const canView = useCallback((section) => ["view", "edit"].includes(permissions[section]), [permissions]);
  const load = useCallback(() => {
    if (canView("brands") || canView("content")) api.get("/admin/catalog").then((r) => setData(r.data)).catch((e) => toast.error(errMsg(e)));
    if (canView("content")) api.get("/admin/spotlight").then((r) => setSpot(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [canView]);
  useEffect(() => { if (user?.is_admin) load(); }, [user?.is_admin, load]);

  const onSaved = (kind, doc) => {
    const field = kind === "brands" ? "slug" : "key";
    setData((current) => ({ ...current, [kind]: current[kind].map((item) => item[field] === doc[field] ? doc : item) }));
    refresh();
  };
  if (!user) return <Gate title="Admin panel" text="Sign in with an authorized account to manage YuktiCart." action={<button data-testid="admin-signin-btn" onClick={() => requireAuth(() => {})} className="mt-6 rounded-full bg-[#172536] px-6 py-3 text-sm font-semibold text-white">Sign in</button>} />;
  if (!user.is_admin) return <Gate title="Admins only" text="This account does not have section access to the admin panel." />;
  const tabs = TABS.filter(([, , section]) => canView(section));
  if (user.is_super_admin) tabs.push(["permissions", "Permissions", "permissions"]);

  return (
    <main data-testid="admin-page" className="mx-auto max-w-7xl px-5 pb-24 pt-32 sm:px-8">
      <p className="overline flex items-center gap-2"><ShieldCheck className="h-4 w-4" />{user.role === "super_admin" ? "Super Admin" : "Admin panel"}</p>
      <h1 className="mt-2 font-display text-3xl font-bold tracking-tight text-[#172536] sm:text-4xl">Manage YuktiCart</h1>
      <p className="mt-2 max-w-2xl text-[#475569]">Your available sections and editing controls follow the permissions assigned to this account.</p>
      <Tabs defaultValue={tabs[0][0]} className="mt-8">
        <TabsList className="h-auto flex-wrap justify-start gap-1 rounded-full border border-[#E2DDD6] bg-white p-1.5">{tabs.map(([value, label]) => <TabsTrigger key={value} value={value} data-testid={`admin-tab-${value}`} className={trig}>{label}</TabsTrigger>)}</TabsList>
        <TabsContent value="users" className="mt-6"><UsersAdmin /></TabsContent>
        <TabsContent value="brands" className="mt-6"><AccessSection level={permissions.brands}>{data ? <BrandsAdmin brands={data.brands} categories={data.brand_categories} readOnly={permissions.brands === "view"} onSaved={(doc) => onSaved("brands", doc)} /> : <p className="text-sm text-[#64748B]">Loading…</p>}</AccessSection></TabsContent>
        <TabsContent value="giftcards" className="mt-6"><AccessSection level={permissions.gift_cards}><GiftCardOrdersAdmin readOnly={permissions.gift_cards === "view"} /></AccessSection></TabsContent>
        <TabsContent value="clicks" className="mt-6"><ClicksAdmin /></TabsContent>
        <TabsContent value="postbacks" className="mt-6"><PostbacksAdmin /></TabsContent>
        <TabsContent value="withdrawals" className="mt-6"><AccessSection level={permissions.withdrawals}><WithdrawalsAdmin readOnly={permissions.withdrawals === "view"} /></AccessSection></TabsContent>
        <TabsContent value="spotlight" className="mt-6"><AccessSection level={permissions.content}>{spot ? <SpotlightAdmin items={spot} setItems={setSpot} readOnly={permissions.content === "view"} /> : <p className="text-sm text-[#64748B]">Loading…</p>}</AccessSection></TabsContent>
        <TabsContent value="sections" className="mt-6"><AccessSection level={permissions.content}>{data ? <SectionsAdmin banners={data.banners} onSaved={onSaved} readOnly={permissions.content === "view"} /> : <p className="text-sm text-[#64748B]">Loading…</p>}</AccessSection></TabsContent>
        <TabsContent value="categories" className="mt-6"><AccessSection level={permissions.content}>{data ? <CategoriesAdmin categories={data.categories} onSaved={onSaved} readOnly={permissions.content === "view"} /> : <p className="text-sm text-[#64748B]">Loading…</p>}</AccessSection></TabsContent>
        <TabsContent value="reviews" className="mt-6"><AccessSection level={permissions.reviews}><AdminModeration readOnly={permissions.reviews === "view"} /></AccessSection></TabsContent>
        <TabsContent value="claims" className="mt-6"><AccessSection level={permissions.claims}><OrderClaimsAdmin readOnly={permissions.claims === "view"} /></AccessSection></TabsContent>
        {user.is_super_admin && <TabsContent value="permissions" className="mt-6"><PermissionsAdmin /></TabsContent>}
      </Tabs>
    </main>
  );
}