import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import axios from "axios";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import AccessPeriodFields from "./AccessPeriodFields";
import {
  AccessPeriod,
  AccessWindow,
  accessPeriodFromWindow,
  accessWindowFromPeriod,
  isAccessPeriodValid,
} from "./accessPeriod";

type AccessPeriodDialogProps = {
  name: string | null;
  window?: AccessWindow;
  onClose: () => void;
  onSaved: () => void;
};

/** Black Star: edit when an enrolled person is authorized. */
export default function AccessPeriodDialog({
  name,
  window,
  onClose,
  onSaved,
}: AccessPeriodDialogProps) {
  const { t } = useTranslation(["views/faceLibrary"]);
  const [period, setPeriod] = useState<AccessPeriod>(() =>
    accessPeriodFromWindow(window),
  );
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (name) {
      setPeriod(accessPeriodFromWindow(window));
    }
  }, [name, window]);

  const save = () => {
    if (!name) {
      return;
    }
    setSaving(true);
    axios
      .put(`faces/${name}/access`, accessWindowFromPeriod(period))
      .then(() => {
        toast.success(t("access.saved", { name }), { position: "top-center" });
        onSaved();
        onClose();
      })
      .catch((error) => {
        toast.error(error.response?.data?.message || t("access.saveFailed"), {
          position: "top-center",
        });
      })
      .finally(() => setSaving(false));
  };

  return (
    <Dialog open={!!name} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{t("access.title")}</DialogTitle>
          <DialogDescription>
            {t("access.stepDescription", { name })}
          </DialogDescription>
        </DialogHeader>
        <AccessPeriodFields value={period} onChange={setPeriod} />
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            {t("button.cancel", { ns: "common" })}
          </Button>
          <Button
            variant="select"
            disabled={saving || !isAccessPeriodValid(period)}
            onClick={save}
          >
            {t("button.save", { ns: "common" })}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
