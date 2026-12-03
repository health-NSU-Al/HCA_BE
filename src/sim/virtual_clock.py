"""가상 시계. 시연에서 07:10 → 21:00을 몇 분 만에 넘기려고 실제 시계·스케줄러 대신 쓴다."""

from datetime import datetime, timedelta


class VirtualClock:
    """시연용 시계. 시각을 맞추면 그때부터는 직접 넘길 때만 시간이 흐른다.

    Attributes:
        _now: 맞춰 둔 가상 시각. None이면 실제 시각을 쓴다.
    """

    def __init__(self) -> None:
        """실제 시각을 따르는 상태로 시작한다."""
        self._now: datetime | None = None

    def now(self) -> datetime:
        """현재 시각을 돌려준다.

        Returns:
            맞춰 둔 가상 시각. 맞춘 적이 없으면 실제 시각.
        """
        return self._now or datetime.now()

    def set_time(self, moment: datetime) -> None:
        """가상 시각을 맞춘다.

        Args:
            moment: 새 현재 시각.
        """
        self._now = moment

    def advance(self, minutes: int) -> None:
        """시간을 앞으로 넘긴다.

        Args:
            minutes: 넘길 분.
        """
        self._now = self.now() + timedelta(minutes=minutes)

    def reset(self) -> None:
        """실제 시각을 따르도록 되돌린다."""
        self._now = None


# 왜 하나만 두나: 화면·플로우·DB가 같은 시각을 봐야 기록 시각이 어긋나지 않는다
clock = VirtualClock()
