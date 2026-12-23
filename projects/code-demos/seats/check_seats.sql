-- 수업 과제의 배정 규칙을 가상 좌석으로 재구성한 SQLite 예제
-- 새 메모리 DB에서 실행한다. 친구 쌍은 작은 번호를 먼저 저장한다.
CREATE TEMP TABLE seats (
    exam INTEGER NOT NULL, student INTEGER NOT NULL, row_no INTEGER NOT NULL,
    seat_no INTEGER NOT NULL, major TEXT NOT NULL,
    PRIMARY KEY (exam, student), UNIQUE (exam, row_no, seat_no)
);
CREATE TEMP TABLE friends (
    lo INTEGER NOT NULL, hi INTEGER NOT NULL,
    CHECK (lo < hi), PRIMARY KEY (lo, hi)
);
INSERT INTO friends VALUES (1,2), (3,4);
INSERT INTO seats VALUES
    (1,1,1,1,'A'), (1,2,1,2,'B'), (1,3,1,3,'C'),
    (1,4,2,1,'A'), (1,5,2,2,'C'), (1,6,2,3,'C'),
    (2,1,1,1,'A');

-- 같은 시험과 줄에서 바로 오른쪽 학생만 확인한다.
CREATE TEMP VIEW review_pairs AS
SELECT a.exam, a.student AS left_id, b.student AS right_id,
       (f.lo IS NOT NULL) AS friends, (a.major = b.major) AS same_major
FROM seats AS a
JOIN seats AS b ON a.exam = b.exam AND a.row_no = b.row_no
               AND b.seat_no = a.seat_no + 1
LEFT JOIN friends AS f ON f.lo = MIN(a.student, b.student)
                      AND f.hi = MAX(a.student, b.student)
WHERE a.major = b.major OR f.lo IS NOT NULL;

SELECT * FROM review_pairs ORDER BY exam, left_id;
