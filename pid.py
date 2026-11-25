import time

class PID():
	"""PID制御class
	
	:param float Kp: pゲイン（比例ゲイン）
	:param float Ki: iゲイン（積分ゲイン）
	:param float Kd: dゲイン（微分ゲイン）
	"""

	def __init__(self, Kp: float, Ki: float, Kd: float):
		self._Kp, self._Ki, self._Kd = Kp, Ki, Kd
		self._pErr, self._iErr, self._dErr = .0, .0, .0
		self._preErr = .0
		self._integralMax = 255 / self._Ki if self._Ki != .0 else .0
		self._dt = .0
		self._timer = time.perf_counter()

	def pid_out(self, tagRPM: float, nowRPM: float) -> int:
		"""pidの計算

		:param float tagRPM: RPM目標値
		:param float nowRPM: RPM現在値
		"""

		self._dt = time.perf_counter() - self._timer
		self._timer = time.perf_counter()

		self._pErr = tagRPM - nowRPM

		if tagRPM == .0:
			self._iErr, self._preErr = .0, .0
			return 0

		self._iErr += self._pErr * self._dt
		self._iErr = min(self._integralMax, max(-self._integralMax, self._iErr))

		self._dErr = (self._pErr - self._preErr) / self._dt
		self._preErr = self._pErr

		return int(self._Kp * self._pErr + self._Ki * self._iErr - self._Kd * self._dErr)
