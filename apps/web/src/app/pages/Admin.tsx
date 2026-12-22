import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RefreshCw, UserPlus } from "lucide-react";
import { useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/form";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { RequirePermission } from "../components/Forbidden";
import { PageHeader } from "../components/PageHeader";
import { MultiSelect } from "../components/MultiSelect";
import { downloadBlob, fileName } from "../export";
import { formatDateTime, formatDecimal } from "../format";

type AdminUser = { user_id: string; email: string; display_name: string; role: string; seller_id: string | null; is_active: boolean; created_at: string };
type AuditEntry = { audit_id: number; ts: string; actor_id: string | null; actor_email: string | null; action: string; resource: string | null; detail: Record<string, unknown> };
type Component = { name: string; status: "ok" | "degraded" | "down"; detail: string; latency_ms: number | null };
type SystemStatus = { version: string; environment: string; checked_at: string; components: Component[]; model_settings: Record<string, unknown> };

const ROLES = ["admin", "analyst", "seller", "viewer"] as const;
const ACTIONS = ["login", "login_failed", "logout", "refresh_reuse_detected", "user_create", "user_update", "role_change", "password_change", "password_change_failed", "data_export", "copilot_run", "benchmark_start"];

const createSchema = z
  .object({
    email: z.email("Enter a valid email address."),
    display_name: z.string().trim().min(1, "Enter a name.").max(120),
    role: z.enum(ROLES),
    seller_id: z.string().trim().max(80).optional(),
    password: z.string().min(12, "Use at least 12 characters.").max(128),
  })
  .refine((v) => (v.role === "seller") === !!v.seller_id, { path: ["seller_id"], message: "A seller id is required for the seller role and not allowed for others." });
type CreateValues = z.infer<typeof createSchema>;

function CreateUser({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { api } = useAuth();
  const client = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const { register, handleSubmit, reset, watch, formState: { errors, isSubmitting } } = useForm<CreateValues>({ resolver: zodResolver(createSchema), defaultValues: { role: "viewer" } });
  const role = watch("role");
  const submit = handleSubmit(async (values) => {
    setProblem(null);
    try {
      await api("/api/v1/admin/users", { method: "POST", body: JSON.stringify({ ...values, seller_id: values.role === "seller" ? values.seller_id : undefined }) });
      toast.success("User created");
      reset({ role: "viewer" });
      await client.invalidateQueries({ queryKey: ["admin-users"] });
      onClose();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "The user could not be created.");
    }
  });
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogTitle className="text-h4">New user</DialogTitle>
        <DialogDescription>The user signs in with this email and password and can change the password in Settings.</DialogDescription>
        <form onSubmit={submit} noValidate className="grid gap-4">
          {problem ? <p role="alert" className="rounded-md border border-danger/40 bg-danger-soft p-2 text-sm font-semibold text-danger">{problem}</p> : null}
          <Field label="Email" error={errors.email?.message}>{(a) => <Input {...a} type="email" autoComplete="off" {...register("email")} />}</Field>
          <Field label="Name" error={errors.display_name?.message}>{(a) => <Input {...a} autoComplete="off" {...register("display_name")} />}</Field>
          <label className="grid gap-1.5 text-sm font-semibold">
            Role
            <select {...register("role")} className="h-11 rounded-md border border-border bg-card px-3 font-normal">
              {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </label>
          {role === "seller" ? <Field label="Seller id" error={errors.seller_id?.message} hint="The seller account this user may see.">{(a) => <Input {...a} autoComplete="off" {...register("seller_id")} />}</Field> : null}
          <Field label="Initial password" error={errors.password?.message}>{(a) => <Input {...a} type="password" autoComplete="new-password" {...register("password")} />}</Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={isSubmitting}>{isSubmitting ? "Creating..." : "Create user"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Users() {
  const { api, user } = useAuth();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => api<AdminUser[]>("/api/v1/admin/users") });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api<AdminUser>(`/api/v1/admin/users/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: () => {
      toast.success("User updated");
      return client.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "The user could not be updated."),
  });
  return (
    <section aria-label="Users" className="grid gap-3">
      <div className="flex items-center justify-between">
        <h2 className="text-h4">Users</h2>
        <Button onClick={() => setOpen(true)}><UserPlus /> New user</Button>
      </div>
      {users.isPending ? <Skeleton className="h-40 w-full" /> : null}
      {users.isError ? <p role="alert" className="text-danger">The users could not be loaded. {users.error.message}</p> : null}
      {users.data ? (
        <Table aria-label="Users">
          <TableHead><tr><TableHeader>User</TableHeader><TableHeader>Role</TableHeader><TableHeader>Seller</TableHeader><TableHeader>Status</TableHeader><TableHeader>Created</TableHeader><TableHeader><span className="sr-only">Actions</span></TableHeader></tr></TableHead>
          <TableBody>
            {users.data.map((u) => {
              const self = u.user_id === user?.user_id;
              return (
                <TableRow key={u.user_id} data-testid="user-row">
                  <TableCell><span className="block font-semibold">{u.display_name}</span><span className="block text-caption text-muted-foreground">{u.email}</span></TableCell>
                  <TableCell>
                    <select aria-label={`Role of ${u.email}`} value={u.role} disabled={self || update.isPending} onChange={(e) => update.mutate({ id: u.user_id, body: { role: e.target.value, seller_id: e.target.value === "seller" ? u.seller_id ?? undefined : undefined } })} className="h-9 rounded-md border border-border bg-card px-2 disabled:opacity-60">
                      {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                    </select>
                  </TableCell>
                  <TableCell className="font-mono text-xs">{u.seller_id ?? "\u2014"}</TableCell>
                  <TableCell><Badge variant={u.is_active ? "success" : "neutral"}>{u.is_active ? "Active" : "Disabled"}</Badge></TableCell>
                  <TableCell>{formatDateTime(u.created_at)}</TableCell>
                  <TableCell>
                    {self ? <span className="text-caption text-muted-foreground">This is you</span> : (
                      <Button variant="outline" size="sm" disabled={update.isPending} onClick={() => update.mutate({ id: u.user_id, body: { is_active: !u.is_active } })}>{u.is_active ? "Disable" : "Enable"}</Button>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      ) : null}
      <p className="text-sm text-muted-foreground">You cannot change your own role or disable yourself. Disabling a user closes their sessions at once.</p>
      <CreateUser open={open} onClose={() => setOpen(false)} />
    </section>
  );
}

function AuditLog() {
  const { api } = useAuth();
  const [actions, setActions] = useState<string[]>([]);
  const [actor, setActor] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [extra, setExtra] = useState<AuditEntry[]>([]);
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => api<AdminUser[]>("/api/v1/admin/users") });
  const query = useMemo(() => {
    const p = new URLSearchParams();
    for (const a of actions) p.append("action", a);
    if (actor) p.set("actor_id", actor);
    if (from) p.set("date_from", from);
    if (to) p.set("date_to", to);
    return p;
  }, [actions, actor, from, to]);
  const log = useQuery({ queryKey: ["admin-audit", query.toString()], queryFn: () => api<AuditEntry[]>(`/api/v1/admin/audit-log?limit=50&${query}`) });
  const rows = [...(log.data ?? []), ...extra];
  const more = useMutation({
    mutationFn: () => api<AuditEntry[]>(`/api/v1/admin/audit-log?limit=50&before_id=${rows[rows.length - 1]!.audit_id}&${query}`),
    onSuccess: (next) => setExtra((e) => [...e, ...next]),
  });
  const reset = () => setExtra([]);
  const exportCsv = async () => {
    try {
      const text = await api<string>(`/api/v1/admin/audit-log.csv?limit=5000&${query}`);
      downloadBlob(new Blob([text], { type: "text/csv;charset=utf-8" }), fileName("audit log", "csv"));
    } catch {
      toast.error("The audit log could not be exported.");
    }
  };
  return (
    <section aria-label="Audit log" className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-h4">Audit log</h2>
        <MultiSelect label="Action" options={ACTIONS.map((a) => ({ value: a, label: a }))} value={actions} onChange={(v) => { setActions(v); reset(); }} />
        <label className="flex items-center gap-1.5 text-sm"><span className="text-muted-foreground">User</span>
          <select value={actor} onChange={(e) => { setActor(e.target.value); reset(); }} className="h-9 max-w-48 rounded-md border border-border bg-card px-2">
            <option value="">Everyone</option>
            {users.data?.map((u) => <option key={u.user_id} value={u.user_id}>{u.email}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-sm"><span className="text-muted-foreground">From</span><input type="date" value={from} onChange={(e) => { setFrom(e.target.value); reset(); }} className="h-9 rounded-md border border-border bg-card px-2" /></label>
        <label className="flex items-center gap-1.5 text-sm"><span className="text-muted-foreground">To</span><input type="date" value={to} onChange={(e) => { setTo(e.target.value); reset(); }} className="h-9 rounded-md border border-border bg-card px-2" /></label>
        <Button variant="outline" size="sm" className="ml-auto" onClick={exportCsv}><Download /> Export CSV</Button>
      </div>
      {log.isPending ? <Skeleton className="h-40 w-full" /> : null}
      {log.isError ? <p role="alert" className="text-danger">The audit log could not be loaded. {log.error.message}</p> : null}
      {log.data && rows.length === 0 ? <p className="rounded-lg border border-dashed border-border p-6 text-center text-muted-foreground">No entries match these filters.</p> : null}
      {rows.length ? (
        <Table aria-label="Audit log entries">
          <TableHead><tr><TableHeader>When</TableHeader><TableHeader>User</TableHeader><TableHeader>Action</TableHeader><TableHeader>Resource</TableHeader><TableHeader>Detail</TableHeader></tr></TableHead>
          <TableBody>
            {rows.map((e) => (
              <TableRow key={e.audit_id} data-testid="audit-row">
                <TableCell className="whitespace-nowrap">{formatDateTime(e.ts)}</TableCell>
                <TableCell>{e.actor_email ?? "\u2014"}</TableCell>
                <TableCell><Badge variant={e.action.includes("failed") || e.action.includes("reuse") ? "danger" : "neutral"}>{e.action}</Badge></TableCell>
                <TableCell className="break-all font-mono text-xs">{e.resource ?? "\u2014"}</TableCell>
                <TableCell className="break-all font-mono text-xs">{Object.keys(e.detail).length ? JSON.stringify(e.detail) : ""}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : null}
      {rows.length >= 50 ? <Button variant="outline" className="justify-self-center" onClick={() => more.mutate()} disabled={more.isPending}>Load older entries</Button> : null}
    </section>
  );
}

const STATUS = { ok: "success", degraded: "warning", down: "danger" } as const;
const WORD = { ok: "Healthy", degraded: "Degraded", down: "Down" } as const;

function System() {
  const { api } = useAuth();
  const status = useQuery({ queryKey: ["admin-system"], queryFn: () => api<SystemStatus>("/api/v1/admin/system"), refetchInterval: 30_000 });
  const settings = status.data?.model_settings ?? {};
  const flat = Object.entries(settings).filter(([k]) => k !== "editable");
  return (
    <section aria-label="System" className="grid gap-4">
      <div className="flex items-center justify-between">
        <h2 className="text-h4">System health</h2>
        <Button variant="outline" size="sm" onClick={() => status.refetch()} disabled={status.isFetching}><RefreshCw className={status.isFetching ? "animate-spin" : undefined} /> Check again</Button>
      </div>
      {status.isPending ? <Skeleton className="h-32 w-full" /> : null}
      {status.isError ? <p role="alert" className="text-danger">The system status could not be loaded. {status.error.message}</p> : null}
      {status.data ? (
        <>
          <ul className="grid gap-3 md:grid-cols-3" aria-label="Components">
            {status.data.components.map((c) => (
              <li key={c.name} className="rounded-xl border border-border bg-card p-4" data-testid="component">
                <div className="flex items-center justify-between gap-2"><h3 className="font-semibold">{c.name}</h3><Badge variant={STATUS[c.status]}>{WORD[c.status]}</Badge></div>
                <p className="mt-1 text-sm text-muted-foreground">{c.detail}</p>
                {c.latency_ms !== null ? <p className="num mt-1 text-caption text-muted-foreground">{formatDecimal(c.latency_ms)} ms</p> : null}
              </li>
            ))}
          </ul>
          <p className="text-caption text-muted-foreground">Version {status.data.version}, {status.data.environment}. Checked {formatDateTime(status.data.checked_at)}.</p>
          <div className="rounded-xl border border-border bg-card p-4">
            <h3 className="text-h4">Model and retrieval settings</h3>
            <p className="mb-3 text-sm text-muted-foreground">Read-only. These come from the environment (see <code>.env</code>), so a change needs a restart; no screen writes them.</p>
            <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[12rem_1fr]" data-testid="model-settings">
              {flat.map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-muted-foreground">{k.replace(/_/g, " ")}</dt>
                  <dd className="break-words">{typeof v === "object" && v !== null ? <code className="font-mono text-xs">{JSON.stringify(v)}</code> : String(v)}</dd>
                </div>
              ))}
            </dl>
          </div>
        </>
      ) : null}
    </section>
  );
}

function AdminInner() {
  return (
    <>
      <PageHeader title="Administration" path="/app/admin" description="Manage users, read the audit log, and check the health of the system." />
      <Tabs defaultValue="users">
        <TabsList aria-label="Administration sections">
          <TabsTrigger value="users">Users</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
          <TabsTrigger value="system">System</TabsTrigger>
        </TabsList>
        <TabsContent value="users"><Users /></TabsContent>
        <TabsContent value="audit"><AuditLog /></TabsContent>
        <TabsContent value="system"><System /></TabsContent>
      </Tabs>
    </>
  );
}

export default function Admin() {
  return (
    <RequirePermission permission="users:manage" what="Administration">
      <AdminInner />
    </RequirePermission>
  );
}
