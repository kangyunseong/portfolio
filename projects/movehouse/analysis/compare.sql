-- 같은 지점의 가로 배치와 세로 배치를 연결해 세로 기준 변화량을 계산한다.
SELECT a.x_cm, a.y_cm,
       ROUND(b.distance_cm - a.distance_cm, 1) AS delta_cm,
       b.turn_deg - a.turn_deg AS delta_deg
FROM layouts AS a
JOIN layouts AS b ON a.x_cm = b.x_cm AND a.y_cm = b.y_cm
WHERE a.desk_deg = 0 AND b.desk_deg = 90
  AND a.status = 'reachable' AND b.status = 'reachable'
ORDER BY a.y_cm DESC, a.x_cm;
