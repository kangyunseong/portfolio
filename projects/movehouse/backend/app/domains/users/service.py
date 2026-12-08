from app.core.errors import ServiceError

from .models import User
from .repository import UserRepository
from .schemas import (
    HousingPreferences,
    SignupMobilityPreferences,
    MobilityProfile,
    UserUpdate,
)


class UserService:
    def __init__(self, repository: UserRepository):
        self.repository = repository

    def update(self, user: User, request: UserUpdate) -> User:
        return self.repository.update(user, name=request.name)

    def mobility_preferences(self, user: User) -> SignupMobilityPreferences:
        if user.mobility_preferences is None:
            raise ServiceError(
                404,
                "mobility_preferences_not_found",
                "선택 이동 조건을 아직 저장하지 않았습니다.",
            )
        return SignupMobilityPreferences.model_validate(user.mobility_preferences)

    def save_mobility_preferences(
        self, user: User, request: SignupMobilityPreferences
    ) -> SignupMobilityPreferences:
        self.repository.update(
            user, mobility_preferences=request.model_dump(mode="json")
        )
        return request

    def preferences(self, user: User) -> HousingPreferences:
        if user.housing_preferences is None:
            raise ServiceError(
                404, "preferences_not_found", "Housing preferences have not been saved."
            )
        return HousingPreferences.model_validate(user.housing_preferences)

    def save_preferences(
        self, user: User, request: HousingPreferences
    ) -> HousingPreferences:
        self.repository.update(
            user, housing_preferences=request.model_dump(mode="json")
        )
        return request

    def mobility(self, user: User) -> MobilityProfile:
        if user.mobility is None:
            raise ServiceError(
                404, "mobility_not_found", "Mobility profile has not been saved."
            )
        return MobilityProfile.model_validate(user.mobility)

    def save_mobility(self, user: User, request: MobilityProfile) -> MobilityProfile:
        # Bind the stored spatial profile to its authenticated account.
        profile = request.user_profile.model_copy(update={"id": str(user.id)})
        result = request.model_copy(update={"user_profile": profile})
        self.repository.update(user, mobility=result.model_dump(mode="json"))
        return result
