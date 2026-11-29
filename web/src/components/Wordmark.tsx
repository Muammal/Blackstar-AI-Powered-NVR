import { cn } from "@/lib/utils";
import wordmarkUrl from "../../images/branding/blackstar-wordmark.png";

type WordmarkProps = {
  className?: string;
};

/**
 * Full Black Star lockup (ring + name), cut from the supplied brand artwork.
 * The PNG is white on transparent; it is inverted to black in light mode.
 */
export default function Wordmark({ className }: WordmarkProps) {
  return (
    <img
      src={wordmarkUrl}
      alt="Black Star"
      draggable={false}
      className={cn("invert dark:invert-0", className)}
    />
  );
}
