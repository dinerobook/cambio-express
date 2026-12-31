import { changeAchDays } from "../api/batches";
import { useToast } from "../components/ui";
import { useT } from "../i18n";
import { formatDate } from "./datetime";

/** Save the days and say where they are. The answer is the pull that
 *  has them, which may be another than `from`, the one on screen. */
export function useChangeAchDays() {
  const t = useT();
  const toast = useToast();
  return async (
    scheduleId: number, scheduledOn: string, days: string[], from = scheduledOn,
  ) => {
    const { pull } = await changeAchDays({
      schedule_id: scheduleId, scheduled_on: scheduledOn, days,
    });
    toast({
      message: pull.scheduled_on === from
        ? t("ach.daysSaved")
        : t("ach.daysSavedIn", { day: formatDate(pull.bank_day) }),
      tone: "success",
    });
    return pull;
  };
}
