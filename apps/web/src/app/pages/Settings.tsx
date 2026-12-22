import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Monitor, Moon, Sun, Trash2 } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/form";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { PageHeader } from "../components/PageHeader";
import { filtersFromSaved, serializeFilters } from "../filters";
import { formatDateTime } from "../format";
import { useTheme, type Preference } from "../theme";
import type { SavedView } from "../types";

const profileSchema = z.object({ display_name: z.string().trim().min(1, "Enter a name.").max(120, "Use at most 120 characters.") });
const passwordSchema = z
  .object({
    current_password: z.string().min(1, "Enter your current password."),
    new_password: z.string().min(12, "Use at least 12 characters.").max(128, "Use at most 128 characters."),
    confirm: z.string(),
  })
  .refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "The two passwords do not match." })
  .refine((v) => v.new_password !== v.current_password, { path: ["new_password"], message: "Choose a password you have not used here." });

function Profile() {
  const { user, api, updateUser } = useAuth();
  const { register, handleSubmit, formState: { errors, isSubmitting, isDirty } } = useForm({ resolver: zodResolver(profileSchema), defaultValues: { display_name: user?.display_name ?? "" } });
  const submit = handleSubmit(async (values) => {
    try {
      const updated = await api<{ display_name: string }>("/api/v1/me/profile", { method: "PATCH", body: JSON.stringify(values) });
      updateUser({ display_name: updated.display_name });
      toast.success("Profile saved");
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "The profile could not be saved.");
    }
  });
  return (
    <section aria-label="Profile" className="grid max-w-xl gap-4">
      <h2 className="text-h4">Profile</h2>
      <dl className="grid gap-2 text-sm sm:grid-cols-[8rem_1fr]">
        <dt className="text-muted-foreground">Email</dt><dd>{user?.email}</dd>
        <dt className="text-muted-foreground">Role</dt><dd className="capitalize">{user?.role}</dd>
        {user?.seller_id ? <><dt className="text-muted-foreground">Seller account</dt><dd className="font-mono text-xs">{user.seller_id}</dd></> : null}
      </dl>
      <form onSubmit={submit} noValidate className="grid gap-4">
        <Field label="Display name" error={errors.display_name?.message}>{(a) => <Input {...a} autoComplete="name" {...register("display_name")} />}</Field>
        <div><Button type="submit" disabled={!isDirty || isSubmitting}>{isSubmitting ? "Saving..." : "Save profile"}</Button></div>
      </form>
      <p className="text-sm text-muted-foreground">Your email, role and seller scope are managed by an administrator.</p>
    </section>
  );
}

function Password() {
  const { api } = useAuth();
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<number | null>(null);
  const { register, handleSubmit, reset, formState: { errors, isSubmitting } } = useForm({ resolver: zodResolver(passwordSchema) });
  const submit = handleSubmit(async ({ current_password, new_password }) => {
    setProblem(null);
    setDone(null);
    try {
      const result = await api<{ other_sessions_closed: number }>("/api/v1/auth/password", { method: "POST", body: JSON.stringify({ current_password, new_password }) });
      setDone(result.other_sessions_closed);
      reset();
    } catch (error) {
      setProblem(error instanceof ApiError ? (error.status === 403 ? "The current password is not correct." : error.message) : "The password could not be changed.");
    }
  });
  return (
    <section aria-label="Password" className="grid max-w-xl gap-4">
      <h2 className="text-h4">Change password</h2>
      <form onSubmit={submit} noValidate className="grid gap-4">
        {problem ? <p role="alert" className="rounded-md border border-danger/40 bg-danger-soft p-3 font-semibold text-danger">{problem}</p> : null}
        {done !== null ? <p role="status" className="rounded-md border border-success/40 bg-success-soft p-3 font-semibold text-success">Password changed. {done > 0 ? `${done} other ${done === 1 ? "session was" : "sessions were"} signed out.` : "No other sessions were open."}</p> : null}
        <Field label="Current password" error={errors.current_password?.message}>{(a) => <Input {...a} type="password" autoComplete="current-password" {...register("current_password")} />}</Field>
        <Field label="New password" hint="At least 12 characters." error={errors.new_password?.message}>{(a) => <Input {...a} type="password" autoComplete="new-password" {...register("new_password")} />}</Field>
        <Field label="Repeat the new password" error={errors.confirm?.message}>{(a) => <Input {...a} type="password" autoComplete="new-password" {...register("confirm")} />}</Field>
        <div><Button type="submit" disabled={isSubmitting}>{isSubmitting ? "Changing..." : "Change password"}</Button></div>
      </form>
    </section>
  );
}

function Views() {
  const { api, user } = useAuth();
  const client = useQueryClient();
  const key = ["saved-views-all", user?.user_id];
  const list = useQuery({ queryKey: key, queryFn: () => api<{ views: SavedView[] }>("/api/v1/me/saved-views") });
  const remove = useMutation({
    mutationFn: (id: string) => api<void>(`/api/v1/me/saved-views/${id}`, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: key }),
    onError: () => toast.error("The view could not be deleted."),
  });
  const views = list.data?.views ?? [];
  return (
    <section aria-label="Saved views" className="grid max-w-2xl gap-3">
      <h2 className="text-h4">Saved views</h2>
      <p className="text-sm text-muted-foreground">Named filters you saved on the dashboards. Open one to go to its page with the filters applied.</p>
      {list.isPending ? <Skeleton className="h-24 w-full" /> : null}
      {list.isError ? <p role="alert" className="text-danger">Saved views could not be loaded.</p> : null}
      {list.data && views.length === 0 ? <p className="rounded-lg border border-dashed border-border p-6 text-center text-muted-foreground">You have no saved views. Save one from the filter bar of any dashboard.</p> : null}
      <ul className="grid gap-2">
        {views.map((v) => (
          <li key={v.view_id} className="flex items-center gap-3 rounded-lg border border-border bg-card p-3" data-testid="saved-view">
            <div className="min-w-0 flex-1">
              <Link to={{ pathname: `/app${v.page === "overview" ? "" : `/${v.page}`}`, search: serializeFilters(filtersFromSaved(v.filters)).toString() }} className="block truncate font-semibold text-accent underline-offset-2 hover:underline">{v.name}</Link>
              <span className="text-caption text-muted-foreground"><Badge variant="neutral">{v.page}</Badge> saved {formatDateTime(v.created_at)}</span>
            </div>
            <Button variant="ghost" size="icon" aria-label={`Delete saved view ${v.name}`} onClick={() => remove.mutate(v.view_id)}><Trash2 /></Button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Appearance() {
  const { preference, setPreference } = useTheme();
  const options: { value: Preference; label: string; icon: typeof Sun }[] = [
    { value: "light", label: "Light", icon: Sun },
    { value: "dark", label: "Dark", icon: Moon },
    { value: "system", label: "Match my system", icon: Monitor },
  ];
  return (
    <section aria-label="Appearance" className="grid max-w-xl gap-3">
      <h2 className="text-h4">Theme</h2>
      <div role="radiogroup" aria-label="Theme" className="grid gap-2 sm:grid-cols-3">
        {options.map((o) => (
          <button key={o.value} type="button" role="radio" aria-checked={preference === o.value} onClick={() => setPreference(o.value)} className={cn("flex min-h-14 items-center gap-2 rounded-lg border p-3 text-left font-semibold", preference === o.value ? "border-accent bg-accent-soft text-accent-soft-foreground" : "border-border bg-card hover:bg-muted")}>
            <o.icon aria-hidden="true" className="size-5" /> {o.label}
          </button>
        ))}
      </div>
      <p className="text-sm text-muted-foreground">The choice is kept in this browser only. The public website always uses the light theme.</p>
    </section>
  );
}

export default function Settings() {
  return (
    <>
      <PageHeader title="Settings" path="/app/settings" description="Your profile, password, saved views and theme." />
      <Tabs defaultValue="profile">
        <TabsList aria-label="Settings sections">
          <TabsTrigger value="profile">Profile</TabsTrigger>
          <TabsTrigger value="password">Password</TabsTrigger>
          <TabsTrigger value="views">Saved views</TabsTrigger>
          <TabsTrigger value="appearance">Theme</TabsTrigger>
        </TabsList>
        <TabsContent value="profile"><Profile /></TabsContent>
        <TabsContent value="password"><Password /></TabsContent>
        <TabsContent value="views"><Views /></TabsContent>
        <TabsContent value="appearance"><Appearance /></TabsContent>
      </Tabs>
    </>
  );
}
