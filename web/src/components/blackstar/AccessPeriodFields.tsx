import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  AccessPeriod,
  HOUR,
  isAccessPeriodValid,
  toLocalInput,
} from "./accessPeriod";

type AccessPeriodFieldsProps = {
  value: AccessPeriod;
  onChange: (value: AccessPeriod) => void;
};

/** Black Star: choose permanent or temporary (from–until) authorization. */
export default function AccessPeriodFields({
  value,
  onChange,
}: AccessPeriodFieldsProps) {
  const { t } = useTranslation(["views/faceLibrary"]);

  const setUntilAfter = (hours: number) => {
    const start = value.from ? new Date(value.from).getTime() : Date.now();
    onChange({ ...value, until: toLocalInput(start + hours * HOUR) });
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex gap-2" role="radiogroup">
        <Button
          type="button"
          role="radio"
          aria-checked={!value.temporary}
          variant={value.temporary ? "default" : "select"}
          onClick={() => onChange({ ...value, temporary: false })}
        >
          {t("access.permanent")}
        </Button>
        <Button
          type="button"
          role="radio"
          aria-checked={value.temporary}
          variant={value.temporary ? "select" : "default"}
          onClick={() => onChange({ ...value, temporary: true })}
        >
          {t("access.temporary")}
        </Button>
      </div>

      <p className="text-sm text-muted-foreground">
        {value.temporary
          ? t("access.temporaryDesc")
          : t("access.permanentDesc")}
      </p>

      {value.temporary && (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="access-from">{t("access.from")}</Label>
              <Input
                id="access-from"
                type="datetime-local"
                value={value.from}
                onChange={(e) => onChange({ ...value, from: e.target.value })}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="access-until">{t("access.until")}</Label>
              <Input
                id="access-until"
                type="datetime-local"
                value={value.until}
                onChange={(e) => onChange({ ...value, until: e.target.value })}
              />
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">
              {t("access.quickSet")}
            </span>
            {[
              { hours: 8, key: "access.hours8" },
              { hours: 24, key: "access.day1" },
              { hours: 24 * 7, key: "access.week1" },
              { hours: 24 * 30, key: "access.days30" },
            ].map(({ hours, key }) => (
              <Button
                key={key}
                type="button"
                size="sm"
                variant="outline"
                className="h-7 px-2"
                onClick={() => setUntilAfter(hours)}
              >
                {t(key)}
              </Button>
            ))}
          </div>
          {!isAccessPeriodValid(value) && (
            <p className="text-sm text-destructive-foreground">
              {t("access.invalid")}
            </p>
          )}
        </>
      )}
    </div>
  );
}
