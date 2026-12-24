from django.db import models
from django.contrib.auth.models import AbstractUser, UserManager


class CustomUserManager(UserManager):
    def create_superuser(self, *args, **extra_fields):
        # Made from the command line by someone trusted.
        extra_fields.setdefault('email_verified', True)
        return super().create_superuser(*args, **extra_fields)


# Create your models here.
class CustomUser(AbstractUser):
    email = models.EmailField(unique=True)
    email_verified = models.BooleanField(default=False)
    profile_picture = models.ImageField(upload_to='profile_pics/', blank=True, null=True)

    objects = CustomUserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    def save(self, *args, **kwargs):
        # Emails are login identifiers, so keep them unique regardless of case.
        self.email = self.email.lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.username