import { zodResolver } from "@hookform/resolvers/zod";
import { CheckCircle2 } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import { z } from "zod";
import { PageHero } from "@/components/site/Sections";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Textarea } from "@/components/ui/form";
import { ApiError, apiFetch } from "@/lib/api";
import { Seo } from "@/lib/seo";

export const contactSchema = z.object({
  name: z.string().trim().min(2, "Enter your name.").max(120, "The name is too long."),
  email: z.email("Enter a valid email address."),
  company: z.string().trim().max(160, "The company name is too long.").optional(),
  message: z.string().trim().min(10, "Write at least 10 characters.").max(4000, "The message is too long (4000 characters at most)."),
  website: z.string().max(200).optional(), // honeypot
});
type ContactValues = z.infer<typeof contactSchema>;

export default function Contact() {
  const [sent, setSent] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<ContactValues>({ resolver: zodResolver(contactSchema), defaultValues: { website: "" } });

  const onSubmit = handleSubmit(async (values) => {
    setProblem(null);
    try {
      await apiFetch("/api/v1/public/contact", {
        method: "POST",
        body: JSON.stringify({ ...values, company: values.company || null, website: values.website ?? "" }),
      });
      setSent(true);
    } catch (error) {
      if (error instanceof ApiError && error.status === 422 && error.fields) {
        for (const [field, message] of Object.entries(error.fields)) {
          if (field in contactSchema.shape) setError(field as keyof ContactValues, { message });
        }
        setProblem("Some fields need attention.");
      } else if (error instanceof ApiError && error.status === 429) {
        setProblem("Too many requests from this address. Please try again later.");
      } else {
        setProblem(error instanceof ApiError ? error.message : "Something went wrong. Please try again.");
      }
    }
  });

  return (
    <>
      <Seo title="Contact" path="/contact" description="Request a demo or ask a question about the platform." />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: "Contact" }]} eyebrow="Contact" title="Request a demo or ask a question">
        Tell us what you would like to see. Your message is stored so that a maintainer can reply. See the{" "}
        <Link className="font-semibold text-accent underline" to="/legal/privacy">privacy notice</Link>.
      </PageHero>
      <section className="section-y">
        <div className="container-page max-w-2xl">
          {sent ? (
            <EmptyState icon={<CheckCircle2 aria-hidden="true" />} title="Thank you, your message was received">
              A maintainer will reply to the address you gave. You can keep exploring in the meantime.
            </EmptyState>
          ) : (
            <form onSubmit={onSubmit} noValidate className="grid gap-6" aria-describedby={problem ? "form-problem" : undefined}>
              {problem ? (
                <p id="form-problem" role="alert" className="rounded-md border border-danger/40 bg-danger-soft p-3 font-semibold text-danger">
                  {problem}
                </p>
              ) : null}
              <Field label="Name" required error={errors.name?.message}>
                {(a) => <Input {...a} autoComplete="name" {...register("name")} />}
              </Field>
              <Field label="Work email" required error={errors.email?.message}>
                {(a) => <Input {...a} type="email" autoComplete="email" {...register("email")} />}
              </Field>
              <Field label="Company" hint="Optional." error={errors.company?.message}>
                {(a) => <Input {...a} autoComplete="organization" {...register("company")} />}
              </Field>
              <Field label="Message" required error={errors.message?.message}>
                {(a) => <Textarea {...a} {...register("message")} />}
              </Field>
              {/* Honeypot: hidden from people and assistive technology. Bots fill it, and the API discards the request. */}
              <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
                <label>
                  Website
                  <input type="text" tabIndex={-1} autoComplete="off" {...register("website")} />
                </label>
              </div>
              <div>
                <Button type="submit" size="lg" disabled={isSubmitting}>
                  {isSubmitting ? "Sending..." : "Send message"}
                </Button>
              </div>
            </form>
          )}
        </div>
      </section>
    </>
  );
}
