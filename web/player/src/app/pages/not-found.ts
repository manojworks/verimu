import { ChangeDetectionStrategy, Component } from '@angular/core';

import { Nothing } from './nothing';

@Component({
  selector: 'v-not-found',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [Nothing],
  template: `<v-nothing heading="We can't find that page." />`,
})
export class NotFoundPage {}
