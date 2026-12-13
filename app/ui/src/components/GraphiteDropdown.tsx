import { CaretDown, Check } from "@phosphor-icons/react";
import { motion } from "motion/react";
import { useEffect, useId, useRef, useState } from "react";

export interface DropdownOption {
  value: string;
  label: string;
  meta?: string;
}

interface GraphiteDropdownProps {
  value: string;
  options: DropdownOption[];
  onChange: (value: string) => void;
  ariaLabel: string;
  className?: string;
  mono?: boolean;
}

export function GraphiteDropdown({
  value,
  options,
  onChange,
  ariaLabel,
  className = "",
  mono = false,
}: GraphiteDropdownProps) {
  const [open, setOpen] = useState(false);
  const [highlightIdx, setHighlightIdx] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const listboxId = useId();

  const selected = options.find((o) => o.value === value) ?? options[0];

  useEffect(() => {
    if (!open) return;

    const onDocMouseDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onDocKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.code === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocMouseDown);
    window.addEventListener("keydown", onDocKeyDown, true);
    return () => {
      document.removeEventListener("mousedown", onDocMouseDown);
      window.removeEventListener("keydown", onDocKeyDown, true);
    };
  }, [open]);

  const toggleOpen = () => {
    setOpen((prev) => {
      if (!prev) {
        const curIdx = Math.max(
          0,
          options.findIndex((o) => o.value === value)
        );
        setHighlightIdx(curIdx);
      }
      return !prev;
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape" || e.code === "Escape") {
      if (open) {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
      }
      return;
    }
    if (!open) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggleOpen();
      }
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlightIdx((i) => (i + 1) % Math.max(1, options.length));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlightIdx((i) => (i - 1 + options.length) % Math.max(1, options.length));
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      const opt = options[highlightIdx];
      if (opt) {
        onChange(opt.value);
        setOpen(false);
      }
    } else if (e.key === "Tab") {
      setOpen(false);
    }
  };

  return (
    <div ref={rootRef} className={`relative inline-block ${className}`}>
      <button
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listboxId}
        aria-label={ariaLabel}
        onClick={toggleOpen}
        onKeyDown={handleKeyDown}
        className={`btn-tactile px-2.5 py-1.5 text-xs rounded-[10px] border flex items-center justify-between gap-2 cursor-pointer min-w-[126px] ${
          mono ? "font-mono-tech" : ""
        }`}
        style={{
          backgroundColor: "#131317",
          borderColor: open ? "#32323C" : "#23232A",
          color: "#F4F4F6",
        }}
      >
        <span className="truncate">{selected?.label ?? value}</span>
        <CaretDown
          size={12}
          weight="bold"
          className="shrink-0 transition-transform duration-150"
          style={{
            color: "#848492",
            transform: open ? "rotate(180deg)" : "rotate(0deg)",
          }}
        />
      </button>

      {open && (
        <motion.div
          id={listboxId}
          role="listbox"
          aria-label={ariaLabel}
          initial={{ opacity: 0, y: -4 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.1 }}
          className="absolute right-0 mt-1.5 min-w-full w-max max-w-[240px] max-h-60 overflow-y-auto rounded-[11px] border p-1 z-50 shadow-2xl"
          style={{
            backgroundColor: "#131317",
            borderColor: "#32323C",
            color: "#F4F4F6",
          }}
        >
          {options.map((opt, idx) => {
            const isSelected = opt.value === value;
            const isHighlighted = idx === highlightIdx;
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                aria-selected={isSelected}
                onMouseEnter={() => setHighlightIdx(idx)}
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
                className={`w-full px-2.5 py-1.5 text-xs rounded-[8px] flex items-center justify-between gap-3 text-left cursor-pointer transition-colors ${
                  mono ? "font-mono-tech" : ""
                }`}
                style={{
                  backgroundColor: isSelected || isHighlighted ? "#1B1B21" : "#131317",
                  color: isSelected ? "#F4F4F6" : "#C8C8D2",
                }}
              >
                <span className="truncate">{opt.label}</span>
                <span className="flex items-center gap-1.5 shrink-0">
                  {opt.meta && (
                    <span className="text-[11px] font-mono-tech" style={{ color: "#848492" }}>
                      {opt.meta}
                    </span>
                  )}
                  {isSelected && <Check size={12} weight="bold" style={{ color: "#F4F4F6" }} />}
                </span>
              </button>
            );
          })}
        </motion.div>
      )}
    </div>
  );
}
