import { forwardRef } from "react";
import { LuCloudUpload } from "react-icons/lu";
import { cn } from "@/lib/utils";

type FrigatePlusIconProps = {
  className?: string;
  onClick?: () => void;
};

const FrigatePlusIcon = forwardRef<HTMLDivElement, FrigatePlusIconProps>(
  ({ className, onClick }, ref) => {
    return (
      <div
        ref={ref}
        className={cn("relative flex items-center", className)}
        onClick={onClick}
      >
        {/* Neutral icon for the external Frigate+ submission service. */}
        <LuCloudUpload className="size-full" />
      </div>
    );
  },
);

export default FrigatePlusIcon;
