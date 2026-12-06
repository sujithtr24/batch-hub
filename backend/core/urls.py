from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import api

router = DefaultRouter()
router.register("batches", api.BatchViewSet, basename="batch")
router.register("courses", api.CourseViewSet)
router.register("enrollments", api.EnrollmentViewSet, basename="enrollment")
router.register("syllabus", api.SyllabusViewSet, basename="syllabus")
router.register("exams", api.ExamViewSet, basename="exam")

urlpatterns = [
    path("auth/login/", api.login),
    path("me/", api.me),
    path("auth/forgot/", api.forgot_password),
    path("auth/change-password/", api.change_password),
    path("faculty/<int:pk>/reset-password/", api.reset_password),
    path("dashboard/", api.dashboard),
    path("faculty/", api.faculty),
    path("slot-grid/", api.slot_grid),
    path("holidays/", api.holidays),
    path("holidays/<int:pk>/", api.holiday_delete),
    path("mock-templates/", api.mock_templates),
    path("", include(router.urls)),
]
