import { cn } from "@/lib/utils";

type LogoProps = {
  className?: string;
};

/** Black Star brand mark: a single open ring that inherits the text colour. */
export default function Logo({ className }: LogoProps) {
  return (
    <svg
      viewBox="0 0 512 512"
      role="img"
      aria-label="Black Star"
      className={cn("text-current", className)}
    >
      <circle
        cx="256"
        cy="256"
        r="220"
        fill="none"
        stroke="currentColor"
        strokeWidth="36"
      />
    </svg>
  );
}
