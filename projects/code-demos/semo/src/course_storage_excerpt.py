# Original crawl_travel_course function only. Dependencies are supplied by demo.py.
def crawl_travel_course(driver, course_info):
    """여행 코스 크롤링 함수"""
    print(f"🔍 {course_info['name']} 크롤링 중...")
    
    driver.get(course_info["url"])
    time.sleep(2)
    
    # 코스 정보 저장
    db = SessionLocal()
    
    # 기존 코스 삭제 (중복 방지)
    existing_course = db.query(Course).filter(Course.name == course_info["name"]).first()
    if existing_course:
        # 기존 코스와 연결된 장소들도 삭제
        db.query(CoursePlace).filter(CoursePlace.course_id == existing_course.id).delete()
        db.delete(existing_course)
        db.commit()
        print(f"🔄 기존 코스 삭제: {course_info['name']}")
    
    # 새 코스 생성
    new_course = Course(
        name=course_info["name"],
        detail_url=course_info["url"]
    )
    db.add(new_course)
    db.commit()
    db.refresh(new_course)
    course_id = new_course.id
    
    print(f"✅ 코스 생성 완료: {course_info['name']} (ID: {course_id})")
    
    # 코스에 포함된 장소들 크롤링
    course_elements = driver.find_elements(By.CSS_SELECTOR, "div.course")
    
    for i, element in enumerate(course_elements):
        try:
            # 장소명 추출
            title_element = element.find_element(By.CSS_SELECTOR, ".txt_box .tit span")
            place_name = title_element.text.strip()
            
            # 설명 추출
            desc_element = element.find_element(By.CSS_SELECTOR, ".txt_box p")
            description = desc_element.text.strip()
            
            # 주소 추출
            address_element = element.find_element(By.CSS_SELECTOR, ".f_wrap p")
            address_text = address_element.text.strip()
            # "주소" 텍스트 제거
            address = address_text.replace("주소", "").strip()
            
            print(f"   📍 {place_name} - {address}")
            
            # 주소를 위도/경도로 변환
            lat, lng = get_coordinates_from_address(address)
            if lat is None or lng is None:
                print(f"   ⚠️ 좌표 변환 실패: {place_name}")
                lat, lng = 0.0, 0.0
            else:
                print(f"   🗺️ 좌표 변환 완료: {lat}, {lng}")
            
            # CoursePlace 테이블에만 저장 (코스-장소 연결)
            # 중복 체크
            existing_course_place = db.query(CoursePlace).filter(
                CoursePlace.course_id == course_id,
                CoursePlace.place_name == place_name
            ).first()
            
            if not existing_course_place:
                new_course_place = CoursePlace(
                    course_id=course_id,
                    place_name=place_name
                )
                db.add(new_course_place)
                print(f"   🔗 코스-장소 연결 완료: {place_name}")
            else:
                print(f"   ⚠️ 이미 연결된 장소: {place_name}")
            
        except Exception as e:
            print(f"   ❌ 장소 크롤링 오류: {e}")
            continue
    
    db.commit()
    db.close()
    print(f"🎉 {course_info['name']} 크롤링 완료!")
    return course_id
