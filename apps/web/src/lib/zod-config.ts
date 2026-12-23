import { z } from "zod";

// Zod compiles validators with `new Function` when the browser allows it, and probes for that by
// trying. Under a Content Security Policy without 'unsafe-eval' the probe is reported as a
// violation, so the compiled mode is switched off. Form schemas are tiny; the cost is nil.
z.config({ jitless: true });
