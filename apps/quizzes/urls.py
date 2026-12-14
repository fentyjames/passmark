"""
Quiz App URL Configuration
"""
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import QuizViewSet, QuestionViewSet, QuizAttemptViewSet, QuestionBankViewSet

router = DefaultRouter()
router.register(r'quizzes', QuizViewSet, basename='quiz')
router.register(r'quiz-attempts', QuizAttemptViewSet, basename='quiz-attempt')
router.register(r'question-banks', QuestionBankViewSet, basename='question-bank')

# Nested questions under quizzes
# In main urls, add: path('api/v1/quizzes/<uuid:quiz_id>/questions/', QuestionViewSet.as_view({...}))

urlpatterns = [
    path('', include(router.urls)),
]
