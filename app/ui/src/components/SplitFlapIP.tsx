import { useEffect, useRef } from "react";

interface SplitFlapIPProps {
  value: string;
}

export function SplitFlapIP({ value }: SplitFlapIPProps) {
  const prevRef = useRef<string>(value);
  const prev = prevRef.current;

  useEffect(() => {
    prevRef.current = value;
  }, [value]);

  const chars = Array.from(value);

  return (
    <div
      className="font-mono-tech text-[26px] sm:text-[32px] font-medium tracking-tight leading-tight break-all min-h-[42px] flex flex-wrap items-center"
      style={{ color: "var(--text)" }}
    >
      {chars.map((ch, idx) => {
        const changed = prev !== value && prev[idx] !== ch;
        return (
          <span
            key={`${idx}-${ch}-${changed ? value : "s"}`}
            className={changed ? "flap-char is-flipping" : "flap-char"}
            style={changed ? { animationDelay: `${Math.min(idx * 18, 280)}ms` } : undefined}
          >
            {ch}
          </span>
        );
      })}
    </div>
  );
}
