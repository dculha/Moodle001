from django.urls import path

from courses.content import DOWN, UP

from . import views

# A quiz is identified by its course item.
QUIZ = "courses/<int:course_id>/quizzes/<int:item_id>"
QUESTION = f"{QUIZ}/questions/<int:question_id>"

urlpatterns = [
    path(
        "courses/<int:course_id>/sections/<int:section_id>/quizzes/new/",
        views.quiz_create,
        name="quiz_create",
    ),
    path(f"{QUIZ}/", views.quiz_detail, name="quiz_detail"),
    path(f"{QUIZ}/edit/", views.quiz_edit, name="quiz_edit"),
    path(f"{QUIZ}/preview/", views.quiz_preview, name="quiz_preview"),
    path(f"{QUIZ}/take/", views.quiz_take, name="quiz_take"),
    path(f"{QUIZ}/attempts/<int:attempt_id>/", views.attempt_detail, name="attempt_detail"),
    path(f"{QUIZ}/questions/new/<slug:type>/", views.question_create, name="question_create"),
    path(f"{QUESTION}/edit/", views.question_edit, name="question_edit"),
    path(
        f"{QUESTION}/move-up/",
        views.question_move,
        {"direction": UP},
        name="question_move_up",
    ),
    path(
        f"{QUESTION}/move-down/",
        views.question_move,
        {"direction": DOWN},
        name="question_move_down",
    ),
    path(f"{QUESTION}/delete/", views.question_delete, name="question_delete"),
]
