import { motion } from "motion/react";
import { useEffect, useRef } from "react";

interface SplitFlapIPProps {
  value: string;
}

const IP_LIKE_RE = /^[0-9a-fA-F.:]+$/;

export function SplitFlapIP({ value }: SplitFlapIPProps) {
  const prevRef = useRef<string>(value);
  const prev = prevRef.current;

  useEffect(() => {
    prevRef.current = value;
  }, [value]);

  const isIp = IP_LIKE_RE.test(value);

  if (!isIp) {
    return (
      <motion.div
        key={value}
        initial={{ opacity: 0.4, y: 3 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.16 }}
        className="text-[24px] sm:text-[30px] font-semibold tracking-tight leading-tight min-h-[40px] flex items-center"
        style={{ color: "var(--text)" }}
      >
        <span className="whitespace-normal break-words">{value}</span>
      </motion.div>
    );
  }

  const chars = Array.from(value);

  return (
    <div
      className="font-mono-tech text-[24px] sm:text-[30px] font-medium tracking-tight leading-tight break-all min-h-[40px] flex flex-wrap items-center"
      style={{ color: "var(--text)" }}
    >
      {chars.map((ch, idx) => {
        const changed = prev !== value && prev[idx] !== ch;
        return (
          <span
            key={`${idx}-${ch}-${changed ? value : "s"}`}
            className={changed ? "flap-char is-flipping" : "flap-char"}
            style={changed ? { animationDelay: `${Math.min(idx * 16, 240)}ms` } : undefined}
          >
            {ch}
          </span>
        );
      })}
    </div>
  );
}
