from django import template

from assistant import essay

register = template.Library()


@register.simple_tag
def essay_defaults(submission, assignment):
    """Editable starting text for the teacher's review. Empty and inert when
    the feature is off, so the grading page is untouched."""
    if not essay.essay_drafts_enabled():
        return {'enabled': False, 'excerpt': '', 'rubric': ''}
    return {
        'enabled': True,
        'excerpt': essay.sanitize_text(submission.content, essay.EXCERPT_MAX_CHARS),
        'rubric': essay.sanitize_text(assignment.description, essay.RUBRIC_MAX_CHARS),
    }
