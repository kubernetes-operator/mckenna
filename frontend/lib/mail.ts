export const campaignStatusLabel: Record<string, string> = {
  pending_approval: "승인 대기", approved: "승인됨", queued: "대기열", sending: "발송 중",
  completed: "완료", partial: "일부 실패", canceled: "취소",
};

export const outboxStatusLabel: Record<string, string> = {
  queued: "대기", sending: "전송 중", accepted: "릴레이 수락", failed: "실패", unknown: "결과 불명",
  suppressed: "수신 거부", bounced: "반송",
};

const ORDER = ["accepted", "queued", "sending", "failed", "unknown", "suppressed", "bounced"];

export function summarizeCounts(by: Record<string, number>): string {
  return ORDER.filter((k) => by[k]).map((k) => `${outboxStatusLabel[k]} ${by[k]}`).join(" · ");
}
