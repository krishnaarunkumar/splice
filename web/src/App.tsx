import { Download } from "lucide-react";
import { MotionConfig, motion } from "motion/react";

export function App() {
  return (
    // Respect the system setting for people who turn animation off.
    <MotionConfig reducedMotion="user">
      <main className="min-h-screen bg-slate-950 px-6 py-10 text-slate-100">
        <div className="mx-auto max-w-3xl">
          <h1 className="text-3xl font-semibold">Splice</h1>
          <motion.section
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-8 rounded-2xl border border-slate-800 p-12 text-center"
          >
            <Download aria-hidden className="mx-auto size-10 text-slate-500" />
            <h2 className="mt-4 text-xl">The dashboard is being built</h2>
            <p className="mt-2 text-slate-400">
              Until then, use the splice command in a terminal.
            </p>
          </motion.section>
        </div>
      </main>
    </MotionConfig>
  );
}
