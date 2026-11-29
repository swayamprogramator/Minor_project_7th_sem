export function previousQuestionIndex(currentIndex, questionCount) {
  return Math.max(0, Math.min(currentIndex, questionCount - 1) - 1);
}

export function nextQuestionIndex(currentIndex, questionCount) {
  return Math.min(Math.max(0, questionCount - 1), currentIndex + 1);
}
