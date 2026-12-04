from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('evaluations', '0005_checkresult_canonical_cnpj_confirmed_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='checkresult',
            name='status',
            field=models.CharField(
                choices=[
                    ('ATENDE', 'Atende'),
                    ('NAO_ATENDE', 'Não Atende'),
                    ('DOC_NAO_APRESENTADO', 'Documento não apresentado'),
                    ('NAO_ENVIADO', 'Não Enviado'),
                    ('NAO_APLICAVEL', 'Não Aplicável'),
                    ('EM_BRANCO', 'Não Avaliado'),
                ],
                default='EM_BRANCO',
                max_length=20,
                verbose_name='Status da Checagem',
            ),
        ),
    ]
