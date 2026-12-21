import { Toaster as Sonner } from "sonner";

/** Toasts. Announced politely to assistive technology by the library. */
export function Toaster() {
  return <Sonner position="bottom-right" closeButton richColors={false} toastOptions={{ classNames: { toast: "!border-border !bg-card !text-foreground" } }} />;
}
export { toast } from "sonner";
